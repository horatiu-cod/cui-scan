"""Teste de integrare pentru aplicatia FastAPI CUI-Scan."""

from pathlib import Path

from fastapi.testclient import TestClient

from cui_scan.clients.onrc import OnrcStore
from cui_scan.models import AnafFiscalData, CompanyReport, CourtCasesSummary, FinancialsSummary, InsolvencyAlert, OnrcData
from cui_scan.web.app import create_app


class _FakeScanner:
    def __init__(self, store: OnrcStore) -> None:
        self.onrc = store

    async def scan(self, raw_cui: str | int) -> CompanyReport:
        if str(raw_cui).strip() == "bad":
            raise ValueError("CUI invalid")
        return CompanyReport(
            cui=14399840,
            cui_valid_checksum=True,
            generated_at="2026-11-30T09:00:00Z",
            anaf=AnafFiscalData(found=True, cui=14399840, denumire="DANTE INTERNATIONAL SA"),
            onrc=OnrcData(available=False, cui="14399840", euid="ROONRC.J2002000372404", euid_estimat=True),
            insolventa=InsolvencyAlert(),
            dosare=CourtCasesSummary(total=0),
            financiar=FinancialsSummary(),
        )


def test_api_routes_and_bpi_upload(tmp_path: Path) -> None:
    store = OnrcStore(db_path=tmp_path / "api_test.db")
    app = create_app(scanner=_FakeScanner(store), onrc_store=store)  # type: ignore[arg-type]
    client = TestClient(app)

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "CUI-Scan" in r_home.text

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_scan = client.get("/api/scan/14399840")
    assert r_scan.status_code == 200
    assert r_scan.json()["anaf"]["denumire"] == "DANTE INTERNATIONAL SA"

    r_bad = client.get("/api/scan/bad")
    assert r_bad.status_code == 400

    r_bpi = client.post(
        "/api/bpi/import",
        files={"file": ("bpi.json", b'[{"cui":"14399840","numar_dosar":"1/3/2026"}]', "application/json")},
    )
    assert r_bpi.status_code == 200
    assert r_bpi.json()["imported"] == 1

    r_status = client.get("/api/onrc/status")
    assert r_status.status_code == 200
    assert r_status.json()["bpi_notices_count"] == 1
