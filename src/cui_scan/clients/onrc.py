"""Client si indexator SQLite pentru datele deschise ONRC (data.gov.ro) si registre BPI/InfoCert."""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Callable

import httpx
from pypdf import PdfReader

from cui_scan.clients.just_ecris import strip_diacritics
from cui_scan.config import settings
from cui_scan.models import (
    AnafRestanteRecord,
    AnafRestanteSummary,
    BpiNotice,
    OnrcData,
    OnrcRepresentative,
    OnrcSyncStatus,
    RelatedCompany,
    SeatHistoryEntry,
)

# Coduri N_STARE_FIRMA care indica insolventa, faliment, dizolvare, lichidare sau radiere
INSOLVENCY_OR_DISSOLUTION_CODES = {
    "1049",  # dizolvare
    "1052",  # lichidare
    "1057",  # reorganizare judiciara
    "1070",  # faliment
    "1073",  # insolvabila
    "1105",  # insolvabila
    "1106",  # deschidere procedura L64/1995
    "1107",  # insolventa
    "1109",  # dizolvare de drept
    "1111",  # dizolvare de drept
    "1113",  # dizolvare judiciara
}

INSOLVENCY_STRICT_CODES = {
    "1057",  # reorganizare judiciara
    "1070",  # faliment
    "1073",  # insolvabila
    "1105",  # insolvabila
    "1106",  # deschidere procedura
    "1107",  # insolventa
}

_DEFAULT_STARE_MAP = {
    "1048": "funcțiune",
    "1049": "dizolvare",
    "1050": "reorganizare - fuziune prin absorbție",
    "1052": "lichidare",
    "1053": "schimbare sediu în alt județ",
    "1054": "reorganizare - divizare parțială",
    "1055": "reorganizare - divizare totală",
    "1056": "schimbare formă juridică",
    "1057": "reorganizare judiciară",
    "1070": "faliment",
    "1073": "insolvabilă (art.117 din Legea nr. 64/1995)",
    "1081": "în curs de înmatriculare",
    "1084": "radiată",
    "1085": "valabilitate sediu expirată",
    "1105": "insolvabilă (art.131 din O.G. nr. 61/2002)",
    "1106": "deschidere procedură cf. Legii nr. 64/1995",
    "1107": "insolvență",
    "1109": "dizolvare de drept",
    "1113": "dizolvare judiciară",
}


def normalize_person_name(name: str) -> str:
    clean = strip_diacritics(name).upper()
    clean = re.sub(r"[^A-Z0-9\s]", " ", clean)
    return " ".join(clean.split())


def build_person_key(nume_norm: str, data_nastere: str, judet: str, localitate: str) -> str:
    dob = data_nastere.strip()
    if dob:
        return f"{nume_norm}|DOB:{dob}"
    loc_key = normalize_person_name(f"{judet} {localitate}")
    if loc_key:
        return f"{nume_norm}|LOC:{loc_key}"
    return f"{nume_norm}|NAME"


def _compose_address(row: dict[str, str]) -> str:
    parts: list[str] = []
    judet = (row.get("ADR_JUDET") or "").strip()
    loc = (row.get("ADR_LOCALITATE") or "").strip()
    sector = (row.get("ADR_SECTOR") or "").strip()
    strada = (row.get("ADR_DEN_STRADA") or "").strip()
    nr = (row.get("ADR_NR_STRADA") or "").strip()
    bloc = (row.get("ADR_BLOC") or "").strip()
    scara = (row.get("ADR_SCARA") or "").strip()
    etaj = (row.get("ADR_ETAJ") or "").strip()
    ap = (row.get("ADR_APARTAMENT") or "").strip()
    comp = (row.get("ADR_COMPLETARE") or "").strip()

    if judet:
        parts.append(f"Jud. {judet}")
    if loc:
        parts.append(loc)
    if sector and f"sector" not in loc.lower():
        parts.append(f"Sector {sector}")
    if strada:
        parts.append(strada)
    if nr:
        parts.append(f"Nr. {nr}")
    if bloc:
        parts.append(f"Bl. {bloc}")
    if scara:
        parts.append(f"Sc. {scara}")
    if etaj:
        parts.append(f"Et. {etaj}")
    if ap:
        parts.append(f"Ap. {ap}")
    if comp:
        parts.append(comp)
    return ", ".join(parts)


def _norm_addr_key(addr: str) -> str:
    return normalize_person_name(addr)


def _parse_snapshot_date_from_name(name: str) -> str:
    m = re.search(r"(\d{2})-(\d{2})-(\d{4})", name)
    if m:
        day, month, year = m.groups()
        return f"{year}-{month}-{day}"
    return dt.date.today().isoformat()


class OnrcStore:
    """Baza de date SQLite locala pentru datele ONRC, istoric sedii, administratori si BPI."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or settings.db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dataset_name TEXT NOT NULL,
                    snapshot_date TEXT NOT NULL,
                    imported_at TEXT NOT NULL,
                    firms_count INTEGER DEFAULT 0,
                    reps_count INTEGER DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS n_stare_firma (
                    cod TEXT PRIMARY KEY,
                    denumire TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS firms (
                    cod_inmatriculare TEXT PRIMARY KEY,
                    cui TEXT NOT NULL,
                    denumire TEXT NOT NULL,
                    data_inmatriculare TEXT DEFAULT '',
                    euid TEXT DEFAULT '',
                    forma_juridica TEXT DEFAULT '',
                    adresa_completa TEXT DEFAULT '',
                    judet TEXT DEFAULT '',
                    localitate TEXT DEFAULT '',
                    web TEXT DEFAULT '',
                    stare_cod TEXT DEFAULT '',
                    stare_text TEXT DEFAULT '',
                    snapshot_date TEXT DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS seat_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cod_inmatriculare TEXT NOT NULL,
                    cui TEXT NOT NULL,
                    adresa_completa TEXT NOT NULL,
                    adresa_norm TEXT NOT NULL,
                    judet TEXT DEFAULT '',
                    localitate TEXT DEFAULT '',
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL,
                    sursa TEXT DEFAULT 'ONRC'
                );
                CREATE TABLE IF NOT EXISTS representatives (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cod_inmatriculare TEXT NOT NULL,
                    cui TEXT DEFAULT '',
                    nume_complet TEXT NOT NULL,
                    nume_normalizat TEXT NOT NULL,
                    calitate TEXT DEFAULT '',
                    data_nastere TEXT DEFAULT '',
                    localitate_nastere TEXT DEFAULT '',
                    judet_nastere TEXT DEFAULT '',
                    tara_nastere TEXT DEFAULT '',
                    localitate TEXT DEFAULT '',
                    judet TEXT DEFAULT '',
                    tara TEXT DEFAULT '',
                    person_key TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS bpi_notices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cui TEXT NOT NULL,
                    denumire TEXT DEFAULT '',
                    numar_dosar TEXT DEFAULT '',
                    instanta TEXT DEFAULT '',
                    numar_buletin TEXT DEFAULT '',
                    data_buletin TEXT DEFAULT '',
                    tip_act TEXT DEFAULT '',
                    stadiu TEXT DEFAULT '',
                    raw_text TEXT DEFAULT '',
                    imported_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS anaf_restante (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cui TEXT NOT NULL,
                    denumire TEXT DEFAULT '',
                    categorie TEXT DEFAULT '',
                    data_publicare TEXT DEFAULT '',
                    buget_stat REAL DEFAULT 0.0,
                    buget_asig_sociale REAL DEFAULT 0.0,
                    buget_somaj REAL DEFAULT 0.0,
                    buget_sanatate REAL DEFAULT 0.0,
                    total_restante REAL DEFAULT 0.0,
                    observatii TEXT DEFAULT '',
                    imported_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_firms_cui ON firms(cui);
                CREATE INDEX IF NOT EXISTS idx_firms_euid ON firms(euid);
                CREATE INDEX IF NOT EXISTS idx_seat_cod ON seat_history(cod_inmatriculare);
                CREATE INDEX IF NOT EXISTS idx_seat_cui ON seat_history(cui);
                CREATE INDEX IF NOT EXISTS idx_rep_cod ON representatives(cod_inmatriculare);
                CREATE INDEX IF NOT EXISTS idx_rep_cui ON representatives(cui);
                CREATE INDEX IF NOT EXISTS idx_rep_pkey ON representatives(person_key);
                CREATE INDEX IF NOT EXISTS idx_rep_nnorm ON representatives(nume_normalizat);
                CREATE INDEX IF NOT EXISTS idx_bpi_cui ON bpi_notices(cui);
                CREATE INDEX IF NOT EXISTS idx_anaf_restante_cui ON anaf_restante(cui);
                """
            )
            # Populam nomenclatorul de baza daca este gol
            cur = conn.execute("SELECT COUNT(*) FROM n_stare_firma")
            if cur.fetchone()[0] == 0:
                conn.executemany(
                    "INSERT OR IGNORE INTO n_stare_firma(cod, denumire) VALUES (?, ?)",
                    list(_DEFAULT_STARE_MAP.items()),
                )

    def get_status(self) -> OnrcSyncStatus:
        with self._connect() as conn:
            firms_count = conn.execute("SELECT COUNT(*) FROM firms").fetchone()[0]
            reps_count = conn.execute("SELECT COUNT(*) FROM representatives").fetchone()[0]
            seat_count = conn.execute("SELECT COUNT(*) FROM seat_history").fetchone()[0]
            bpi_count = conn.execute("SELECT COUNT(*) FROM bpi_notices").fetchone()[0]
            restante_count = conn.execute("SELECT COUNT(*) FROM anaf_restante").fetchone()[0]
            snap = conn.execute(
                "SELECT dataset_name, snapshot_date FROM snapshots ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return OnrcSyncStatus(
            indexed=firms_count > 0,
            db_path=str(self.db_path),
            latest_snapshot_date=snap["snapshot_date"] if snap else "",
            dataset_name=snap["dataset_name"] if snap else "",
            firms_count=firms_count,
            representatives_count=reps_count,
            seat_history_count=seat_count,
            bpi_notices_count=bpi_count,
            anaf_restante_count=restante_count,
        )

    def import_nomenclator_stari(self, lines_iter: Any) -> int:
        reader = csv.DictReader(lines_iter, delimiter="^")
        rows: list[tuple[str, str]] = []
        for row in reader:
            cod = (row.get("COD") or row.get("\ufeffCOD") or "").strip()
            den = (row.get("DENUMIRE") or "").strip()
            if cod and den:
                rows.append((cod, den))
        if not rows:
            return 0
        with self._connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO n_stare_firma(cod, denumire) VALUES (?, ?)",
                rows,
            )
        return len(rows)

    def import_snapshot_from_streams(
        self,
        *,
        dataset_name: str,
        snapshot_date: str,
        stare_lines: Any | None = None,
        firme_lines: Any | None = None,
        rep_lines: Any | None = None,
        nomenclator_lines: Any | None = None,
        progress_cb: Callable[[str, float, str], None] | None = None,
    ) -> dict[str, int]:
        """Importa un snapshot ONRC (streaming, memorie constanta) in SQLite."""
        if nomenclator_lines is not None:
            if progress_cb:
                progress_cb("nomenclator", 5.0, "Import nomenclator stari firma...")
            self.import_nomenclator_stari(nomenclator_lines)

        conn = self._connect()
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-65536")

        stare_map: dict[str, str] = dict(_DEFAULT_STARE_MAP)
        for row in conn.execute("SELECT cod, denumire FROM n_stare_firma"):
            stare_map[row["cod"]] = row["denumire"]

        # 1. Mapam starile curente per COD_INMATRICULARE (daca sunt furnizate)
        firm_states: dict[str, list[str]] = {}
        if stare_lines is not None:
            if progress_cb:
                progress_cb("stari", 15.0, "Procesare OD_STARE_FIRMA.CSV...")
            reader = csv.DictReader(stare_lines, delimiter="^")
            for row in reader:
                cod_inm = (row.get("COD_INMATRICULARE") or row.get("\ufeffCOD_INMATRICULARE") or "").strip()
                cod_st = (row.get("COD") or "").strip()
                if cod_inm and cod_st:
                    firm_states.setdefault(cod_inm, []).append(cod_st)

        # 2. Importam OD_FIRME.CSV si actualizam seat_history
        firms_count = 0
        if firme_lines is not None:
            if progress_cb:
                progress_cb("firme", 35.0, "Import OD_FIRME.CSV in SQLite...")
            reader = csv.DictReader(firme_lines, delimiter="^")
            batch_firms: list[tuple[Any, ...]] = []
            batch_seats: list[tuple[str, str, str, str, str, str]] = []

            for row in reader:
                cod_inm = (row.get("COD_INMATRICULARE") or "").strip()
                if not cod_inm:
                    continue
                cui = (row.get("CUI") or "").strip()
                den = (row.get("DENUMIRE") or row.get("\ufeffDENUMIRE") or "").strip()
                data_inm = (row.get("DATA_INMATRICULARE") or "").strip()
                euid = (row.get("EUID") or "").strip()
                forma = (row.get("FORMA_JURIDICA") or "").strip()
                judet = (row.get("ADR_JUDET") or "").strip()
                loc = (row.get("ADR_LOCALITATE") or "").strip()
                web = (row.get("WEB") or "").strip()
                adresa = _compose_address(row)

                st_codes = firm_states.get(cod_inm, [])
                st_cod_str = ",".join(dict.fromkeys(st_codes))
                st_text_str = "; ".join(
                    dict.fromkeys(stare_map.get(c, f"Cod {c}") for c in st_codes)
                )

                batch_firms.append(
                    (
                        cod_inm,
                        cui,
                        den,
                        data_inm,
                        euid,
                        forma,
                        adresa,
                        judet,
                        loc,
                        web,
                        st_cod_str,
                        st_text_str,
                        snapshot_date,
                    )
                )
                if adresa:
                    batch_seats.append((cod_inm, cui, adresa, _norm_addr_key(adresa), judet, loc))

                firms_count += 1
                if len(batch_firms) >= 10000:
                    self._flush_firms_and_seats(conn, batch_firms, batch_seats, snapshot_date)
                    batch_firms.clear()
                    batch_seats.clear()
                    if progress_cb and firms_count % 100000 == 0:
                        progress_cb("firme", 55.0, f"Importate {firms_count:,} firme...")

            if batch_firms:
                self._flush_firms_and_seats(conn, batch_firms, batch_seats, snapshot_date)

        # Construim map cod_inmatriculare -> cui pentru legarea reprezentantilor
        cod_to_cui: dict[str, str] = {}
        for r in conn.execute("SELECT cod_inmatriculare, cui FROM firms"):
            cod_to_cui[r["cod_inmatriculare"]] = r["cui"]

        # 3. Importam OD_REPREZENTANTI_LEGALI.CSV (inlocuim reprezentantii curenti cu ultimul snapshot)
        reps_count = 0
        if rep_lines is not None:
            if progress_cb:
                progress_cb("reprezentanti", 70.0, "Import OD_REPREZENTANTI_LEGALI.CSV...")
            conn.execute("DELETE FROM representatives")
            reader = csv.DictReader(rep_lines, delimiter="^")
            batch_reps: list[tuple[Any, ...]] = []
            for row in reader:
                cod_inm = (row.get("COD_INMATRICULARE") or row.get("\ufeffCOD_INMATRICULARE") or "").strip()
                nume = (row.get("PERSOANA_IMPUTERNICITA") or "").strip()
                if not cod_inm or not nume:
                    continue
                calitate = (row.get("CALITATE") or "").strip()
                dob = (row.get("DATA_NASTERE") or "").strip()
                loc_n = (row.get("LOCALITATE_NASTERE") or "").strip()
                jud_n = (row.get("JUDET_NASTERE") or "").strip()
                tara_n = (row.get("TARA_NASTERE") or "").strip()
                loc = (row.get("LOCALITATE") or "").strip()
                jud = (row.get("JUDET") or "").strip()
                tara = (row.get("TARA") or "").strip()

                nume_norm = normalize_person_name(nume)
                pkey = build_person_key(nume_norm, dob, jud, loc)
                cui_val = cod_to_cui.get(cod_inm, "")

                batch_reps.append(
                    (
                        cod_inm,
                        cui_val,
                        nume,
                        nume_norm,
                        calitate,
                        dob,
                        loc_n,
                        jud_n,
                        tara_n,
                        loc,
                        jud,
                        tara,
                        pkey,
                    )
                )
                reps_count += 1
                if len(batch_reps) >= 10000:
                    conn.executemany(
                        """
                        INSERT INTO representatives (
                            cod_inmatriculare, cui, nume_complet, nume_normalizat, calitate,
                            data_nastere, localitate_nastere, judet_nastere, tara_nastere,
                            localitate, judet, tara, person_key
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        batch_reps,
                    )
                    conn.commit()
                    batch_reps.clear()
                    if progress_cb and reps_count % 100000 == 0:
                        progress_cb("reprezentanti", 88.0, f"Importati {reps_count:,} reprezentanti...")

            if batch_reps:
                conn.executemany(
                    """
                    INSERT INTO representatives (
                        cod_inmatriculare, cui, nume_complet, nume_normalizat, calitate,
                        data_nastere, localitate_nastere, judet_nastere, tara_nastere,
                        localitate, judet, tara, person_key
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    batch_reps,
                )
                conn.commit()

        conn.execute(
            """
            INSERT INTO snapshots (dataset_name, snapshot_date, imported_at, firms_count, reps_count)
            VALUES (?, ?, ?, ?, ?)
            """,
            (dataset_name, snapshot_date, dt.datetime.now(dt.timezone.utc).isoformat(), firms_count, reps_count),
        )
        conn.commit()
        conn.close()

        if progress_cb:
            progress_cb("done", 100.0, f"Sincronizare completa: {firms_count:,} firme, {reps_count:,} reprezentanti.")
        return {"firms_count": firms_count, "reps_count": reps_count}

    @staticmethod
    def _flush_firms_and_seats(
        conn: sqlite3.Connection,
        batch_firms: list[tuple[Any, ...]],
        batch_seats: list[tuple[str, str, str, str, str, str]],
        snapshot_date: str,
    ) -> None:
        conn.executemany(
            """
            INSERT OR REPLACE INTO firms (
                cod_inmatriculare, cui, denumire, data_inmatriculare, euid,
                forma_juridica, adresa_completa, judet, localitate, web,
                stare_cod, stare_text, snapshot_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            batch_firms,
        )
        # Actualizam istoricul sediilor: inseram doar daca adresa normata difera de ultimul sediu cunoscut
        cods = [s[0] for s in batch_seats]
        existing_latest: dict[str, tuple[int, str]] = {}
        for i in range(0, len(cods), 500):
            chunk = cods[i : i + 500]
            placeholders = ",".join("?" for _ in chunk)
            for row in conn.execute(
                f"""
                SELECT id, cod_inmatriculare, adresa_norm
                FROM seat_history
                WHERE cod_inmatriculare IN ({placeholders})
                ORDER BY id ASC
                """,
                chunk,
            ):
                existing_latest[row["cod_inmatriculare"]] = (row["id"], row["adresa_norm"])

        to_insert: list[tuple[str, str, str, str, str, str, str, str, str]] = []
        to_extend: list[tuple[str, int]] = []
        for cod_inm, cui, adr, adr_norm, judet, loc in batch_seats:
            prev = existing_latest.get(cod_inm)
            if prev and prev[1] == adr_norm:
                to_extend.append((snapshot_date, prev[0]))
            else:
                to_insert.append(
                    (cod_inm, cui, adr, adr_norm, judet, loc, snapshot_date, snapshot_date, "ONRC Open Data")
                )

        if to_extend:
            conn.executemany("UPDATE seat_history SET last_seen = ? WHERE id = ?", to_extend)
        if to_insert:
            conn.executemany(
                """
                INSERT INTO seat_history (
                    cod_inmatriculare, cui, adresa_completa, adresa_norm, judet, localitate,
                    first_seen, last_seen, sursa
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                to_insert,
            )
        conn.commit()

    def add_bpi_notices(self, notices: list[BpiNotice]) -> int:
        if not notices:
            return 0
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO bpi_notices (
                    cui, denumire, numar_dosar, instanta, numar_buletin,
                    data_buletin, tip_act, stadiu, raw_text, imported_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        re.sub(r"\D", "", n.cui),
                        n.denumire,
                        n.numar_dosar,
                        n.instanta,
                        n.numar_buletin,
                        n.data_buletin,
                        n.tip_act,
                        n.stadiu,
                        "",
                        now,
                    )
                    for n in notices
                    if re.sub(r"\D", "", n.cui)
                ],
            )
        return len(notices)

    def get_bpi_notices(self, cui: int) -> list[BpiNotice]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM bpi_notices WHERE cui = ? ORDER BY data_buletin DESC, id DESC",
                (str(cui),),
            ).fetchall()
        return [
            BpiNotice(
                cui=r["cui"],
                denumire=r["denumire"],
                numar_dosar=r["numar_dosar"],
                instanta=r["instanta"],
                numar_buletin=r["numar_buletin"],
                data_buletin=r["data_buletin"],
                tip_act=r["tip_act"],
                stadiu=r["stadiu"],
                sursa="BPI ONRC (registrul local importat)",
            )
            for r in rows
        ]

    def add_anaf_restante(self, records: list[AnafRestanteRecord]) -> int:
        if not records:
            return 0
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        rows_to_insert = []
        for rec in records:
            cui_clean = re.sub(r"\D", "", rec.cui)
            if not cui_clean:
                continue
            total = rec.total_restante
            if total == 0.0:
                total = (
                    rec.buget_stat
                    + rec.buget_asig_sociale
                    + rec.buget_somaj
                    + rec.buget_sanatate
                )
            rows_to_insert.append(
                (
                    cui_clean,
                    rec.denumire,
                    rec.categorie,
                    rec.data_publicare,
                    rec.buget_stat,
                    rec.buget_asig_sociale,
                    rec.buget_somaj,
                    rec.buget_sanatate,
                    total,
                    rec.observatii,
                    now,
                )
            )
        if not rows_to_insert:
            return 0
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO anaf_restante (
                    cui, denumire, categorie, data_publicare,
                    buget_stat, buget_asig_sociale, buget_somaj, buget_sanatate,
                    total_restante, observatii, imported_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows_to_insert,
            )
        return len(rows_to_insert)

    def get_anaf_restante(self, cui: int) -> AnafRestanteSummary:
        with self._connect() as conn:
            total_indexed = conn.execute("SELECT COUNT(*) FROM anaf_restante").fetchone()[0]
            rows = conn.execute(
                "SELECT * FROM anaf_restante WHERE cui = ? ORDER BY data_publicare DESC, id DESC",
                (str(cui),),
            ).fetchall()
            latest_row = conn.execute(
                "SELECT MAX(data_publicare) AS max_date FROM anaf_restante"
            ).fetchone()
        latest_date = (latest_row["max_date"] or "") if latest_row else ""

        if not rows:
            if total_indexed == 0:
                msg = (
                    "Lista trimestrială ANAF de datorii nu este importată local. "
                    "Verificați direct pe anaf.ro/restante sau importați fișierul trimestrial (CSV/JSON/PDF)."
                )
            else:
                msg = (
                    f"Nu figurează în lista trimestrială ANAF importată local ({total_indexed:,} înregistrări). "
                    "Lipsa din listă nu garantează datorii zero (se publică trimestrial obligațiile >100.000 lei)."
                )
            return AnafRestanteSummary(
                gasit=False,
                total_restante=0.0,
                data_ultima_actualizare=latest_date,
                inregistrari=[],
                portal_url=settings.anaf_restante_url,
                status_mesaj=msg,
            )

        items = [
            AnafRestanteRecord(
                cui=r["cui"],
                denumire=r["denumire"],
                categorie=r["categorie"],
                data_publicare=r["data_publicare"],
                buget_stat=float(r["buget_stat"] or 0.0),
                buget_asig_sociale=float(r["buget_asig_sociale"] or 0.0),
                buget_somaj=float(r["buget_somaj"] or 0.0),
                buget_sanatate=float(r["buget_sanatate"] or 0.0),
                total_restante=float(r["total_restante"] or 0.0),
                observatii=r["observatii"],
                sursa="ANAF restanțe (registrul local importat)",
            )
            for r in rows
        ]
        latest_total = items[0].total_restante
        return AnafRestanteSummary(
            gasit=True,
            total_restante=latest_total,
            data_ultima_actualizare=items[0].data_publicare or latest_date,
            inregistrari=items,
            portal_url=settings.anaf_restante_url,
            status_mesaj=(
                f"ATENȚIE: Firma apare în lista trimestrială ANAF de obligații fiscale restante "
                f"(total raportat: {latest_total:,.0f} lei)."
            ),
        )

    def add_manual_seat_history(self, cui: int, cod_inm: str, entries: list[SeatHistoryEntry]) -> None:
        if not entries:
            return
        with self._connect() as conn:
            for e in entries:
                norm = _norm_addr_key(e.adresa)
                exists = conn.execute(
                    "SELECT id FROM seat_history WHERE cui = ? AND adresa_norm = ?",
                    (str(cui), norm),
                ).fetchone()
                if not exists:
                    conn.execute(
                        """
                        INSERT INTO seat_history (
                            cod_inmatriculare, cui, adresa_completa, adresa_norm,
                            judet, localitate, first_seen, last_seen, sursa
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            cod_inm or f"CUI-{cui}",
                            str(cui),
                            e.adresa,
                            norm,
                            e.judet,
                            e.localitate,
                            e.first_seen or dt.date.today().isoformat(),
                            e.last_seen or dt.date.today().isoformat(),
                            e.sursa,
                        ),
                    )

    def lookup_company(
        self,
        cui: int,
        nr_reg_com_anaf: str = "",
        adresa_anaf: str = "",
    ) -> OnrcData:
        cui_str = str(cui)
        with self._connect() as conn:
            firm = conn.execute(
                "SELECT * FROM firms WHERE cui = ? LIMIT 1",
                (cui_str,),
            ).fetchone()
            if firm is None and nr_reg_com_anaf:
                firm = conn.execute(
                    "SELECT * FROM firms WHERE cod_inmatriculare = ? LIMIT 1",
                    (nr_reg_com_anaf.strip(),),
                ).fetchone()

            if firm is None:
                est_euid = f"ROONRC.{nr_reg_com_anaf.strip()}" if nr_reg_com_anaf.strip() else ""
                seat_rows = conn.execute(
                    "SELECT * FROM seat_history WHERE cui = ? ORDER BY first_seen ASC, id ASC",
                    (cui_str,),
                ).fetchall()
                seats = [
                    SeatHistoryEntry(
                        adresa=s["adresa_completa"],
                        judet=s["judet"],
                        localitate=s["localitate"],
                        first_seen=s["first_seen"],
                        last_seen=s["last_seen"],
                        sursa=s["sursa"],
                    )
                    for s in seat_rows
                ]
                return OnrcData(
                    available=False,
                    source="Neindexat (ONRC Open Data neincarcat local)",
                    cui=cui_str,
                    cod_inmatriculare=nr_reg_com_anaf.strip(),
                    euid=est_euid,
                    euid_estimat=bool(est_euid),
                    adresa_curenta=adresa_anaf,
                    istoric_sedii=seats,
                    note=(
                        "Datele oficiale ONRC/RECOM (administratori, alte firme ale administratorului, istoric sedii) "
                        "necesita sincronizarea setului deschis ONRC de pe data.gov.ro sau importul unui extras InfoCert/RECOM."
                    ),
                )

            cod_inm = firm["cod_inmatriculare"]
            rep_rows = conn.execute(
                "SELECT * FROM representatives WHERE cod_inmatriculare = ? ORDER BY id ASC",
                (cod_inm,),
            ).fetchall()

            reps: list[OnrcRepresentative] = []
            for r in rep_rows:
                related, total_other = self._find_related_companies(
                    conn=conn,
                    current_cod=cod_inm,
                    current_cui=cui_str,
                    nume_norm=r["nume_normalizat"],
                    data_nastere=r["data_nastere"],
                    judet=r["judet"],
                    localitate=r["localitate"],
                    person_key=r["person_key"],
                )
                reps.append(
                    OnrcRepresentative(
                        nume=r["nume_complet"],
                        calitate=r["calitate"],
                        data_nastere=r["data_nastere"],
                        localitate_nastere=r["localitate_nastere"],
                        judet_nastere=r["judet_nastere"],
                        tara_nastere=r["tara_nastere"],
                        localitate=r["localitate"],
                        judet=r["judet"],
                        tara=r["tara"],
                        person_key=r["person_key"],
                        alte_firme_count=total_other,
                        alte_firme=related,
                    )
                )

            seat_rows = conn.execute(
                """
                SELECT * FROM seat_history
                WHERE cod_inmatriculare = ? OR cui = ?
                ORDER BY first_seen ASC, id ASC
                """,
                (cod_inm, cui_str),
            ).fetchall()
            seats = [
                SeatHistoryEntry(
                    adresa=s["adresa_completa"],
                    judet=s["judet"],
                    localitate=s["localitate"],
                    first_seen=s["first_seen"],
                    last_seen=s["last_seen"],
                    sursa=s["sursa"],
                )
                for s in seat_rows
            ]
            # Daca adresa ANAF in timp real difera de ultimul sediu din snapshot ONRC, o adaugam in timeline
            if adresa_anaf and seats:
                if _norm_addr_key(adresa_anaf) != _norm_addr_key(seats[-1].adresa):
                    seats.append(
                        SeatHistoryEntry(
                            adresa=adresa_anaf,
                            first_seen=dt.date.today().isoformat(),
                            last_seen=dt.date.today().isoformat(),
                            sursa="ANAF v9 (sediu curent raportat)",
                        )
                    )
            elif adresa_anaf and not seats:
                seats.append(
                    SeatHistoryEntry(
                        adresa=adresa_anaf,
                        first_seen=firm["snapshot_date"] or dt.date.today().isoformat(),
                        last_seen=dt.date.today().isoformat(),
                        sursa="ONRC / ANAF",
                    )
                )

        return OnrcData(
            available=True,
            source="ONRC Open Data (data.gov.ro)",
            snapshot_date=firm["snapshot_date"],
            cui=firm["cui"],
            denumire=firm["denumire"],
            cod_inmatriculare=cod_inm,
            data_inmatriculare=firm["data_inmatriculare"],
            euid=firm["euid"] or (f"ROONRC.{cod_inm}" if cod_inm else ""),
            euid_estimat=not bool(firm["euid"]),
            forma_juridica=firm["forma_juridica"],
            adresa_curenta=firm["adresa_completa"] or adresa_anaf,
            stare_cod=firm["stare_cod"],
            stare_text=firm["stare_text"],
            web=firm["web"],
            reprezentanti=reps,
            istoric_sedii=seats,
        )

    def _find_related_companies(
        self,
        *,
        conn: sqlite3.Connection,
        current_cod: str,
        current_cui: str,
        nume_norm: str,
        data_nastere: str,
        judet: str,
        localitate: str,
        person_key: str,
    ) -> tuple[list[RelatedCompany], int]:
        # Prioritizam potrivirea cu data nasterii sau person_key, apoi nume_normalizat
        match_type = "exact_dob" if data_nastere else ("name_location" if (judet or localitate) else "name_only")

        if data_nastere:
            count_row = conn.execute(
                """
                SELECT COUNT(DISTINCT r.cod_inmatriculare)
                FROM representatives r
                WHERE r.person_key = ? AND r.cod_inmatriculare != ? AND (r.cui = '' OR r.cui != ?)
                """,
                (person_key, current_cod, current_cui),
            ).fetchone()
            rows = conn.execute(
                """
                SELECT r.cod_inmatriculare, r.calitate, f.cui, f.denumire, f.euid, f.stare_cod, f.stare_text
                FROM representatives r
                LEFT JOIN firms f ON f.cod_inmatriculare = r.cod_inmatriculare
                WHERE r.person_key = ? AND r.cod_inmatriculare != ? AND (r.cui = '' OR r.cui != ?)
                GROUP BY r.cod_inmatriculare
                LIMIT 100
                """,
                (person_key, current_cod, current_cui),
            ).fetchall()
        else:
            count_row = conn.execute(
                """
                SELECT COUNT(DISTINCT r.cod_inmatriculare)
                FROM representatives r
                WHERE r.nume_normalizat = ? AND r.cod_inmatriculare != ? AND (r.cui = '' OR r.cui != ?)
                """,
                (nume_norm, current_cod, current_cui),
            ).fetchone()
            rows = conn.execute(
                """
                SELECT r.cod_inmatriculare, r.calitate, r.judet, r.localitate,
                       f.cui, f.denumire, f.euid, f.stare_cod, f.stare_text
                FROM representatives r
                LEFT JOIN firms f ON f.cod_inmatriculare = r.cod_inmatriculare
                WHERE r.nume_normalizat = ? AND r.cod_inmatriculare != ? AND (r.cui = '' OR r.cui != ?)
                GROUP BY r.cod_inmatriculare
                LIMIT 100
                """,
                (nume_norm, current_cod, current_cui),
            ).fetchall()

        total = int(count_row[0]) if count_row else 0
        related: list[RelatedCompany] = []
        for row in rows:
            st_codes = {c.strip() for c in (row["stare_cod"] or "").split(",") if c.strip()}
            is_bad = bool(st_codes & INSOLVENCY_OR_DISSOLUTION_CODES) or ("radiat" in (row["stare_text"] or "").lower())
            effective_match = match_type
            if not data_nastere and "judet" in row.keys():
                if judet and row["judet"] == judet:
                    effective_match = "name_location"
                else:
                    effective_match = "name_only"

            related.append(
                RelatedCompany(
                    cui=row["cui"] or "",
                    cod_inmatriculare=row["cod_inmatriculare"],
                    denumire=row["denumire"] or row["cod_inmatriculare"],
                    euid=row["euid"] or "",
                    calitate=row["calitate"] or "",
                    stare_cod=row["stare_cod"] or "",
                    stare_text=row["stare_text"] or "",
                    este_insolventa_sau_radiata=is_bad,
                    potrivire=effective_match,  # type: ignore[arg-type]
                )
            )
        return related, total


async def discover_latest_onrc_resources() -> dict[str, Any]:
    """Descopera automat cele mai recente fisiere CSV oficiale ONRC pe data.gov.ro."""
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        resp = await client.get(
            f"{settings.data_gov_ckan_url}/package_search",
            params={
                "fq": "organization:onrc",
                "sort": "metadata_modified desc",
                "rows": 25,
            },
        )
        resp.raise_for_status()
        results = resp.json().get("result", {}).get("results", [])

    firme_pkgs = [p for p in results if str(p.get("name", "")).startswith("firme-")]
    nom_pkgs = [p for p in results if str(p.get("name", "")).startswith("nomenclatoare-")]
    if not firme_pkgs:
        raise RuntimeError("Nu s-au gasit pachete ONRC 'firme-*' pe data.gov.ro.")

    latest_firme = firme_pkgs[0]
    resources: dict[str, str] = {}
    for res in latest_firme.get("resources", []):
        name = (res.get("name") or "").upper()
        url = res.get("url") or ""
        if "OD_FIRME" in name:
            resources["od_firme"] = url
        elif "OD_REPREZENTANTI_LEGALI" in name:
            resources["od_reprezentanti"] = url
        elif "OD_STARE_FIRMA" in name:
            resources["od_stare"] = url

    if nom_pkgs:
        for res in nom_pkgs[0].get("resources", []):
            name = (res.get("name") or "").upper()
            url = res.get("url") or ""
            if "N_STARE_FIRMA" in name:
                resources["n_stare"] = url

    pkg_name = latest_firme.get("name", "firme-onrc")
    return {
        "dataset_name": pkg_name,
        "snapshot_date": _parse_snapshot_date_from_name(pkg_name),
        "resources": resources,
        "available_firme_datasets": [
            {"name": p.get("name"), "title": p.get("title")} for p in firme_pkgs[:6]
        ],
    }


async def download_and_sync_onrc(
    store: OnrcStore,
    progress_cb: Callable[[str, float, str], None] | None = None,
) -> dict[str, int]:
    """Descarca fisierele CSV oficiale ONRC de pe data.gov.ro si le indexeaza in SQLite."""
    if progress_cb:
        progress_cb("discover", 2.0, "Cautare cel mai recent set de date ONRC pe data.gov.ro...")
    meta = await discover_latest_onrc_resources()
    res = meta["resources"]
    required = ["od_firme", "od_reprezentanti", "od_stare"]
    for key in required:
        if key not in res:
            raise RuntimeError(f"Resursa '{key}' lipseste din setul ONRC {meta['dataset_name']}.")

    tmp_dir = settings.data_dir / "tmp_onrc"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    local_files: dict[str, Path] = {}

    order = [
        ("n_stare", "N_STARE_FIRMA.CSV", 8.0),
        ("od_stare", "OD_STARE_FIRMA.CSV", 16.0),
        ("od_reprezentanti", "OD_REPREZENTANTI_LEGALI.CSV", 28.0),
        ("od_firme", "OD_FIRME.CSV", 45.0),
    ]

    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=120.0), follow_redirects=True) as client:
        for key, fname, pct in order:
            url = res.get(key)
            if not url:
                continue
            target = tmp_dir / fname
            if progress_cb:
                progress_cb("download", pct, f"Descarcare {fname} de pe data.gov.ro...")
            async with client.stream("GET", url) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("content-length") or 0)
                downloaded = 0
                with open(target, "wb") as fh:
                    async for chunk in resp.aiter_bytes(chunk_size=1024 * 256):
                        fh.write(chunk)
                        downloaded += len(chunk)
                        if progress_cb and total > 0 and downloaded % (1024 * 1024 * 16) < 1024 * 256:
                            mb = downloaded / (1024 * 1024)
                            tot_mb = total / (1024 * 1024)
                            progress_cb("download", pct, f"Descarcare {fname}: {mb:.0f} / {tot_mb:.0f} MB")
            local_files[key] = target

    # Deschidem fisierele local in streaming UTF-8-SIG si le importam in SQLite
    nom_f = open(local_files["n_stare"], "r", encoding="utf-8-sig", errors="replace") if "n_stare" in local_files else None
    st_f = open(local_files["od_stare"], "r", encoding="utf-8-sig", errors="replace")
    firme_f = open(local_files["od_firme"], "r", encoding="utf-8-sig", errors="replace")
    rep_f = open(local_files["od_reprezentanti"], "r", encoding="utf-8-sig", errors="replace")
    try:
        return store.import_snapshot_from_streams(
            dataset_name=meta["dataset_name"],
            snapshot_date=meta["snapshot_date"],
            nomenclator_lines=nom_f,
            stare_lines=st_f,
            firme_lines=firme_f,
            rep_lines=rep_f,
            progress_cb=progress_cb,
        )
    finally:
        for fh in (nom_f, st_f, firme_f, rep_f):
            if fh is not None:
                fh.close()


def parse_bpi_upload(filename: str, content: bytes) -> list[BpiNotice]:
    """Parseaza un extras BPI ONRC (JSON, CSV sau PDF/TXT) in notificari structurate."""
    lower = filename.lower()
    if lower.endswith(".json"):
        raw = json.loads(content.decode("utf-8"))
        items = raw if isinstance(raw, list) else raw.get("items", [raw])
        return [BpiNotice.model_validate(item) for item in items]

    if lower.endswith(".csv"):
        text = content.decode("utf-8-sig", errors="replace")
        delim = "^" if "^" in text.splitlines()[0] else (";" if ";" in text.splitlines()[0] else ",")
        reader = csv.DictReader(io.StringIO(text), delimiter=delim)
        notices: list[BpiNotice] = []
        for row in reader:
            norm = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            cui = norm.get("cui") or norm.get("cod_fiscal") or ""
            if not cui:
                continue
            notices.append(
                BpiNotice(
                    cui=cui,
                    denumire=norm.get("denumire") or norm.get("debitor") or "",
                    numar_dosar=norm.get("numar_dosar") or norm.get("dosar") or "",
                    instanta=norm.get("instanta") or norm.get("tribunal") or "",
                    numar_buletin=norm.get("numar_buletin") or norm.get("bpi") or "",
                    data_buletin=norm.get("data_buletin") or norm.get("data") or "",
                    tip_act=norm.get("tip_act") or norm.get("act") or "Act procedural BPI",
                    stadiu=norm.get("stadiu") or "Activ",
                )
            )
        return notices

    # PDF sau text liber BPI / InfoCert
    if lower.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(content))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    else:
        text = content.decode("utf-8", errors="replace")

    cuis = re.findall(r"(?:CUI|CIF|Cod\s+unic\s+de\s+[îi]nregistrare)\s*:?\s*(?:RO)?\s*(\d{2,10})", text, re.I)
    dosare = re.findall(r"\b(\d{1,6}/\d{1,4}/20\d{2})\b", text)
    buletine = re.findall(r"Buletin(?:ul)?[^\d]{0,20}(?:nr\.?\s*)?(\d{1,6}(?:/20\d{2})?)", text, re.I)
    if not cuis:
        return []
    notices = []
    for idx, cui in enumerate(dict.fromkeys(cuis)):
        notices.append(
            BpiNotice(
                cui=cui,
                numar_dosar=dosare[idx] if idx < len(dosare) else (dosare[0] if dosare else ""),
                numar_buletin=buletine[0] if buletine else "",
                tip_act="Extras BPI importat",
                stadiu="Raportat in BPI",
            )
        )
    return notices


def _parse_ro_amount(raw: Any) -> float:
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    if not text:
        return 0.0
    text = re.sub(r"[^\d,.\-]", "", text)
    if not text:
        return 0.0
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        parts = text.split(",")
        if len(parts[-1]) == 2:
            text = text.replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "." in text:
        # In format romanesc, "30.000" sau "1.250.000" reprezinta separator de mii
        if re.fullmatch(r"-?\d{1,3}(?:\.\d{3})+", text):
            text = text.replace(".", "")
    try:
        return float(text)
    except ValueError:
        return 0.0


def parse_anaf_restante_upload(filename: str, content: bytes) -> list[AnafRestanteRecord]:
    """Parseaza o lista trimestriala ANAF de obligatii fiscale restante (JSON, CSV, PDF sau TXT)."""
    lower = filename.lower()
    if lower.endswith(".json"):
        raw = json.loads(content.decode("utf-8"))
        items = raw if isinstance(raw, list) else raw.get("items", [raw])
        return [AnafRestanteRecord.model_validate(item) for item in items]

    if lower.endswith(".csv"):
        text = content.decode("utf-8-sig", errors="replace")
        lines = text.splitlines()
        if not lines:
            return []
        first = lines[0]
        delim = "^" if "^" in first else (";" if ";" in first else ",")
        reader = csv.DictReader(io.StringIO(text), delimiter=delim)
        records: list[AnafRestanteRecord] = []
        for row in reader:
            norm = {
                strip_diacritics(k).strip().lower(): (v or "").strip()
                for k, v in row.items()
                if k
            }
            cui = (
                norm.get("cui")
                or norm.get("cif")
                or norm.get("cod_fiscal")
                or norm.get("cod fiscal")
                or norm.get("cod de identificare fiscala")
                or ""
            )
            if not cui:
                continue
            buget_stat = _parse_ro_amount(
                norm.get("buget_stat") or norm.get("orbs") or norm.get("buget de stat") or norm.get("buget_de_stat")
            )
            buget_asig = _parse_ro_amount(
                norm.get("buget_asig_sociale")
                or norm.get("orpe")
                or norm.get("buget asigurari sociale")
                or norm.get("asigurari sociale")
            )
            buget_somaj = _parse_ro_amount(
                norm.get("buget_somaj") or norm.get("orso") or norm.get("buget somaj") or norm.get("somaj")
            )
            buget_sanatate = _parse_ro_amount(
                norm.get("buget_sanatate") or norm.get("orsn") or norm.get("buget sanatate") or norm.get("sanatate")
            )
            total = _parse_ro_amount(
                norm.get("total_restante")
                or norm.get("total")
                or norm.get("total obligatii")
                or norm.get("datorii")
            )
            if total == 0.0:
                total = buget_stat + buget_asig + buget_somaj + buget_sanatate
            records.append(
                AnafRestanteRecord(
                    cui=cui,
                    denumire=norm.get("denumire") or norm.get("nume") or norm.get("debitor") or "",
                    categorie=norm.get("categorie") or norm.get("tip contribuabil") or "",
                    data_publicare=norm.get("data_publicare") or norm.get("data") or norm.get("trimestru") or "",
                    buget_stat=buget_stat,
                    buget_asig_sociale=buget_asig,
                    buget_somaj=buget_somaj,
                    buget_sanatate=buget_sanatate,
                    total_restante=total,
                    observatii=norm.get("observatii") or "",
                )
            )
        return records

    if lower.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(content))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    else:
        text = content.decode("utf-8", errors="replace")

    cuis = re.findall(r"\b(?:RO)?(\d{6,10})\b", text, re.I)
    if not cuis:
        return []
    return [
        AnafRestanteRecord(
            cui=cui,
            observatii=f"Extras din {filename} (verificati sumele pe anaf.ro/restante)",
        )
        for cui in dict.fromkeys(cuis)
    ]
