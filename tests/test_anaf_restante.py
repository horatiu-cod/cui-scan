"""Teste pentru importul si interogarea listei trimestriale ANAF de datorii restante."""

from pathlib import Path

from fastapi.testclient import TestClient

from cui_scan.clients.onrc import OnrcStore, parse_anaf_restante_upload
from cui_scan.models import AnafFiscalData, CompanyReport, CourtCasesSummary, FinancialsSummary, InsolvencyAlert, OnrcData
from cui_scan.web.app import create_app


class _FakeScanner:
    def __init__(self, store: OnrcStore) -> None:
        self.onrc = store

    async def scan(self, raw_cui: str | int) -> CompanyReport:
        cui_int = int(str(raw_cui).strip())
        return CompanyReport(
            cui=cui_int,
            cui_valid_checksum=True,
            generated_at="2026-12-30T11:00:00Z",
            anaf=AnafFiscalData(found=True, cui=cui_int, denumire="EXEMPLU SRL"),
            restante_anaf=self.onrc.get_anaf_restante(cui_int),
            onrc=OnrcData(available=False, cui=str(cui_int)),
            insolventa=InsolvencyAlert(),
            dosare=CourtCasesSummary(total=0),
            financiar=FinancialsSummary(),
        )


def test_parse_anaf_restante_csv_and_store(tmp_path: Path) -> None:
    csv_bytes = (
        "CUI;Denumire;Categorie;Data;ORBS;ORPE;ORSO;ORSN\n"
        "RO14399840;EXEMPLU SRL;Mijlocii;2026-09-30;120.500,50;30.000;5.000;10.000\n"
    ).encode("utf-8")

    records = parse_anaf_restante_upload("restante_q3.csv", csv_bytes)
    assert len(records) == 1
    assert records[0].buget_stat == 120500.5
    assert records[0].total_restante == 165500.5

    store = OnrcStore(db_path=tmp_path / "restante.db")
    empty_summary = store.get_anaf_restante(14399840)
    assert empty_summary.gasit is False
    assert empty_summary.portal_url == "https://www.anaf.ro/restante/"

    inserted = store.add_anaf_restante(records)
    assert inserted == 1

    summary = store.get_anaf_restante(14399840)
    assert summary.gasit is True
    assert summary.total_restante == 165500.5
    assert summary.data_ultima_actualizare == "2026-09-30"
    assert store.get_status().anaf_restante_count == 1


def test_api_import_anaf_restante_json(tmp_path: Path) -> None:
    store = OnrcStore(db_path=tmp_path / "api_restante.db")
    app = create_app(scanner=_FakeScanner(store), onrc_store=store)  # type: ignore[arg-type]
    client = TestClient(app)

    payload = (
        b'[{"cui":"14399840","denumire":"EXEMPLU SRL","data_publicare":"2026-09-30",'
        b'"buget_stat":150000,"buget_sanatate":20000}]'
    )
    r_imp = client.post(
        "/api/anaf/restante/import",
        files={"file": ("restante.json", payload, "application/json")},
    )
    assert r_imp.status_code == 200
    assert r_imp.json()["imported"] == 1

    r_scan = client.get("/api/scan/14399840")
    assert r_scan.status_code == 200
    rest = r_scan.json()["restante_anaf"]
    assert rest["gasit"] is True
    assert rest["total_restante"] == 170000.0

    r_status = client.get("/api/onrc/status")
    assert r_status.status_code == 200
    assert r_status.json()["anaf_restante_count"] == 1
