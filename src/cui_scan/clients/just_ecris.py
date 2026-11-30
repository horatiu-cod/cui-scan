"""Client SOAP pentru portalul instantelor din Romania (portalquery.just.ro / ECRIS)."""

from __future__ import annotations

import re
import unicodedata
from xml.sax.saxutils import escape

import httpx
from lxml import etree

from cui_scan.config import settings
from cui_scan.models import (
    CourtAppeal,
    CourtCase,
    CourtCasesSummary,
    CourtHearing,
    CourtParty,
)

_LEGAL_FORMS = {
    "SC",
    "SRL",
    "SA",
    "SNC",
    "SCS",
    "SCA",
    "PFA",
    "II",
    "IF",
    "RA",
    "ONG",
    "COOP",
    "SRLD",
    "SRL-D",
}

_INSOLVENCY_KEYWORDS = (
    "insolven",
    "faliment",
    "reorganizare",
    "concordat",
    "lichidare",
    "legea 85/",
    "l 85/",
    "l.85/",
    "procedura insolventei",
)

_CLOSED_PROCEDURE_KEYWORDS = (
    "inchiderea procedurii",
    "dispune inchiderea procedurii",
    "radierea debitoarei",
    "radierea societatii",
    "respinge cererea de deschidere",
)


def strip_diacritics(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def normalize_company_tokens(name: str) -> list[str]:
    # Remove diacritics, uppercase, and collapse legal‑form abbreviations like "S.C." into "SC"
    clean = strip_diacritics(name).upper()
    # First strip periods that are part of legal form abbreviations (e.g., S.C., S.R.L.)
    clean = clean.replace(".", "")
    # Remove any remaining characters that are not alphanumeric, whitespace or hyphen
    clean = re.sub(r"[^A-Z0-9\s-]", " ", clean)
    raw_tokens = [tok.replace("-", "") for tok in clean.split() if tok]
    return [tok for tok in raw_tokens if tok not in _LEGAL_FORMS]


def build_ecris_search_name(company_name: str) -> str:
    """Extrage numele de baza fara forma juridica pentru cautarea in ECRIS."""
    tokens = normalize_company_tokens(company_name)
    core = " ".join(tokens).strip()
    if len(core) >= 4:
        return core
    return strip_diacritics(company_name).strip()


def _party_matches_company(party_name: str, target_tokens: list[str]) -> bool:
    if not target_tokens:
        return False
    party_tokens = normalize_company_tokens(party_name)
    if not party_tokens:
        return False
    # Toate cuvintele cheie ale firmei trebuie sa se regaseasca in ordinea corecta sau ca subset complet
    if party_tokens == target_tokens:
        return True
    target_joined = " ".join(target_tokens)
    party_joined = " ".join(party_tokens)
    if target_joined == party_joined:
        return True
    # Evita potriviri accidentale pe un singur cuvant foarte scurt
    if len(target_tokens) >= 2 and all(tok in party_tokens for tok in target_tokens):
        return True
    if len(target_tokens) == 1 and len(target_tokens[0]) >= 6 and target_tokens[0] in party_tokens:
        return True
    return False


def _is_insolvency_case(categorie: str, obiect: str) -> bool:
    cat_norm = strip_diacritics(categorie).lower()
    obj_norm = strip_diacritics(obiect).lower()
    if "faliment" in cat_norm or "insolven" in cat_norm:
        return True
    return any(kw in obj_norm for kw in _INSOLVENCY_KEYWORDS)


def _is_debtor_role(calitate: str) -> bool:
    cal_norm = strip_diacritics(calitate).lower()
    return "debitor" in cal_norm or "debitoare" in cal_norm


def _check_procedure_active(sedinte: list[CourtHearing], data_modificare: str) -> bool:
    if not sedinte:
        return True
    # Sedintele sunt de obicei ordonate descrescator in ECRIS, dar verificam toate solutiile recente
    for sed in sedinte[:3]:
        sol_text = strip_diacritics(f"{sed.solutie} {sed.solutie_sumar}").lower()
        if any(kw in sol_text for kw in _CLOSED_PROCEDURE_KEYWORDS):
            return False
    return True


def _text(node: etree._Element | None, tag: str, ns: dict[str, str]) -> str:
    if node is None:
        return ""
    el = node.find(f"j:{tag}", ns)
    if el is None or el.text is None:
        return ""
    return el.text.strip()


def parse_ecris_response(xml_bytes: bytes, company_name: str) -> list[CourtCase]:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=True)
    root = etree.fromstring(xml_bytes, parser=parser)
    ns = {"j": "portalquery.just.ro"}
    target_tokens = normalize_company_tokens(company_name)

    cases: list[CourtCase] = []
    seen_keys: set[tuple[str, str]] = set()

    for dosar_el in root.findall(".//j:Dosar", ns):
        numar = _text(dosar_el, "numar", ns)
        institutie = _text(dosar_el, "institutie", ns)
        key = (numar, institutie)
        if not numar or key in seen_keys:
            continue
        seen_keys.add(key)

        parti: list[CourtParty] = []
        matched_roles: list[str] = []
        for p_el in dosar_el.findall("./j:parti/j:DosarParte", ns):
            p_nume = _text(p_el, "nume", ns)
            p_cal = _text(p_el, "calitateParte", ns)
            if p_nume:
                parti.append(CourtParty(nume=p_nume, calitate=p_cal))
                if _party_matches_company(p_nume, target_tokens):
                    matched_roles.append(p_cal or "Parte")

        sedinte: list[CourtHearing] = []
        for s_el in dosar_el.findall("./j:sedinte/j:DosarSedinta", ns):
            sedinte.append(
                CourtHearing(
                    complet=_text(s_el, "complet", ns),
                    data=_text(s_el, "data", ns)[:10],
                    ora=_text(s_el, "ora", ns),
                    solutie=_text(s_el, "solutie", ns),
                    solutie_sumar=_text(s_el, "solutieSumar", ns),
                    data_pronuntare=_text(s_el, "dataPronuntare", ns)[:10],
                    document_sedinta=_text(s_el, "documentSedinta", ns),
                )
            )

        cai_atac: list[CourtAppeal] = []
        for c_el in dosar_el.findall("./j:caiAtac/j:DosarCaleAtac", ns):
            cai_atac.append(
                CourtAppeal(
                    data_declarare=_text(c_el, "dataDeclarare", ns)[:10],
                    parte_declaratoare=_text(c_el, "parteDeclaratoare", ns),
                    tip_cale_atac=_text(c_el, "tipCaleAtac", ns),
                )
            )

        obiect = _text(dosar_el, "obiect", ns)
        categorie = _text(dosar_el, "categorieCazNume", ns) or _text(dosar_el, "categorieCaz", ns)
        stadiu = _text(dosar_el, "stadiuProcesualNume", ns) or _text(dosar_el, "stadiuProcesual", ns)
        data_dosar = _text(dosar_el, "data", ns)[:10]
        data_mod = _text(dosar_el, "dataModificare", ns)[:10]

        calitate_firma = ", ".join(dict.fromkeys(matched_roles)) if matched_roles else ""
        este_insolventa = _is_insolvency_case(categorie, obiect)
        rol_debitor = este_insolventa and any(_is_debtor_role(r) for r in matched_roles)
        pare_activa = _check_procedure_active(sedinte, data_mod) if rol_debitor else False

        cases.append(
            CourtCase(
                numar=numar,
                institutie=institutie,
                departament=_text(dosar_el, "departament", ns),
                obiect=obiect,
                categorie_caz=categorie,
                stadiu_procesual=stadiu,
                data=data_dosar,
                data_modificare=data_mod,
                calitate_firma=calitate_firma,
                rol_insolventa_debitor=rol_debitor,
                este_dosar_insolventa=este_insolventa,
                pare_activa=pare_activa,
                parti=parti,
                sedinte=sedinte,
                cai_atac=cai_atac,
            )
        )

    # Sortare descrescatoare dupa data modificarii / data inregistrarii
    cases.sort(key=lambda d: (d.data_modificare or d.data or ""), reverse=True)
    return cases


class JustEcrisClient:
    """Client SOAP asincron pentru portalquery.just.ro."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._external_client = client

    async def search_cases(self, company_name: str) -> CourtCasesSummary:
        if not company_name.strip():
            return CourtCasesSummary(total=0, error="Numele firmei lipseste pentru cautarea ECRIS.")

        search_term = build_ecris_search_name(company_name)
        soap_body = f"""<?xml version="1.0" encoding="utf-8"?>
<soap12:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
                 xmlns:xsd="http://www.w3.org/2001/XMLSchema"
                 xmlns:soap12="http://www.w3.org/2003/05/soap-envelope">
  <soap12:Body>
    <CautareDosare2 xmlns="portalquery.just.ro">
      <numarDosar></numarDosar>
      <obiectDosar></obiectDosar>
      <numeParte>{escape(search_term)}</numeParte>
    </CautareDosare2>
  </soap12:Body>
</soap12:Envelope>"""

        should_close = self._external_client is None
        client = self._external_client or httpx.AsyncClient(
            timeout=max(settings.http_timeout, 25.0),
            follow_redirects=True,
        )
        try:
            resp = await client.post(
                settings.just_soap_url,
                content=soap_body.encode("utf-8"),
                headers={"Content-Type": "application/soap+xml; charset=utf-8"},
            )
            resp.raise_for_status()
            raw_xml = resp.content
        except httpx.HTTPError as exc:
            return CourtCasesSummary(
                total=0,
                cautat_dupa=search_term,
                error=f"Eroare comunicare portal.just.ro (ECRIS): {exc}",
            )
        finally:
            if should_close:
                await client.aclose()

        try:
            cases = parse_ecris_response(raw_xml, company_name)
        except Exception as exc:
            return CourtCasesSummary(
                total=0,
                cautat_dupa=search_term,
                error=f"Eroare parsare XML ECRIS: {exc}",
            )

        # Pastram cu prioritate dosarele in care firma este potrivita exact ca parte,
        # sau toate daca firma nu a putut fi izolata strict (ex. denumire modificata istoric)
        matched = [c for c in cases if c.calitate_firma]
        final_cases = matched if matched else cases

        return CourtCasesSummary(
            total=len(final_cases),
            cautat_dupa=search_term,
            limita_ecris_atinsa=len(cases) >= 999,
            dosare=final_cases,
        )
