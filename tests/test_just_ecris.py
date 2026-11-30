"""Teste pentru parsarea XML ECRIS si detectia corecta a insolvente/debitor vs creditor."""

from cui_scan.clients.just_ecris import build_ecris_search_name, parse_ecris_response
from cui_scan.models import AnafFiscalData, CourtCasesSummary, OnrcData
from cui_scan.services.scanner import build_insolvency_alert


def test_build_ecris_search_name_strips_legal_form() -> None:
    assert build_ecris_search_name("S.C. EXEMPLU TECH S.R.L.") == "EXEMPLU TECH"
    assert build_ecris_search_name("DANTE INTERNATIONAL SA") == "DANTE INTERNATIONAL"


def test_ecris_distinguishes_debtor_vs_creditor_insolvency() -> None:
    xml = b"""<?xml version="1.0" encoding="utf-8"?>
    <soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope">
      <soap:Body>
        <CautareDosare2Response xmlns="portalquery.just.ro">
          <CautareDosare2Result>
            <Dosar>
              <numar>1234/3/2025</numar>
              <institutie>TribunalulBUCURESTI</institutie>
              <categorieCaz>Faliment</categorieCaz>
              <obiect>procedura insolventei</obiect>
              <data>2025-02-01T00:00:00</data>
              <dataModificare>2026-10-10T00:00:00</dataModificare>
              <parti>
                <DosarParte><nume>SC ALPHA PROD SRL</nume><calitateParte>Debitor</calitateParte></DosarParte>
                <DosarParte><nume>SC EXEMPLU TECH SRL</nume><calitateParte>Creditor</calitateParte></DosarParte>
              </parti>
              <sedinte>
                <DosarSedinta><data>2026-10-10T00:00:00</data><solutie>Amana cauza</solutie><solutieSumar>Continua procedura</solutieSumar></DosarSedinta>
              </sedinte>
            </Dosar>
            <Dosar>
              <numar>9988/3/2026</numar>
              <institutie>TribunalulBUCURESTI</institutie>
              <categorieCaz>Faliment</categorieCaz>
              <obiect>deschidere procedura insolventei la cererea creditorului</obiect>
              <data>2026-05-01T00:00:00</data>
              <dataModificare>2026-11-01T00:00:00</dataModificare>
              <parti>
                <DosarParte><nume>EXEMPLU TECH S.R.L.</nume><calitateParte>Debitor</calitateParte></DosarParte>
              </parti>
              <sedinte>
                <DosarSedinta><data>2026-11-01T00:00:00</data><solutie>Admite cererea</solutie><solutieSumar>Deschide procedura generala</solutieSumar></DosarSedinta>
              </sedinte>
            </Dosar>
          </CautareDosare2Result>
        </CautareDosare2Response>
      </soap:Body>
    </soap:Envelope>"""

    cases = parse_ecris_response(xml, "SC EXEMPLU TECH SRL")
    assert len(cases) == 2

    by_num = {c.numar: c for c in cases}
    assert by_num["1234/3/2025"].calitate_firma == "Creditor"
    assert by_num["1234/3/2025"].rol_insolventa_debitor is False

    assert by_num["9988/3/2026"].calitate_firma == "Debitor"
    assert by_num["9988/3/2026"].rol_insolventa_debitor is True
    assert by_num["9988/3/2026"].pare_activa is True

    alert = build_insolvency_alert(
        anaf=AnafFiscalData(cui=123456),
        onrc=OnrcData(),
        dosare=CourtCasesSummary(total=2, dosare=cases),
        bpi_notices=[],
    )
    assert alert.are_procedura_activa is True
    assert alert.nivel_alerta == "critical"
    assert alert.dosare_active == ["9988/3/2026"]
    assert alert.creditor_in_dosare_insolventa == 1
