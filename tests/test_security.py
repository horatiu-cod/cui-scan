"""Teste pentru middleware-ul de autentificare Basic Auth si rate limiting."""

from pathlib import Path

from fastapi.testclient import TestClient

from cui_scan.clients.onrc import OnrcStore
from cui_scan.models import AnafFiscalData, CompanyReport, CourtCasesSummary, FinancialsSummary, InsolvencyAlert, OnrcData
from cui_scan.web.app import create_app


class _FakeScanner:
    def __init__(self, store: OnrcStore) -> None:
        self.onrc = store

    async def scan(self, raw_cui: str | int) -> CompanyReport:
        return CompanyReport(
            cui=14399840,
            cui_valid_checksum=True,
            generated_at="2026-12-30T10:00:00Z",
            anaf=AnafFiscalData(found=True, cui=14399840, denumire="DANTE INTERNATIONAL SA"),
            onrc=OnrcData(available=False, cui="14399840"),
            insolventa=InsolvencyAlert(),
            dosare=CourtCasesSummary(total=0),
            financiar=FinancialsSummary(),
        )


def test_basic_auth_protects_routes_but_exempts_health(tmp_path: Path) -> None:
    store = OnrcStore(db_path=tmp_path / "auth.db")
    app = create_app(
        scanner=_FakeScanner(store),  # type: ignore[arg-type]
        onrc_store=store,
        auth_username="admin",
        auth_password="secret",
        rate_limit_enabled=False,
    )
    client = TestClient(app)

    assert client.get("/api/health").status_code == 200

    r_unauth = client.get("/api/scan/14399840")
    assert r_unauth.status_code == 401
    assert "Basic" in r_unauth.headers["www-authenticate"]

    r_home_unauth = client.get("/")
    assert r_home_unauth.status_code == 401

    r_wrong = client.get("/api/scan/14399840", auth=("admin", "wrong"))
    assert r_wrong.status_code == 401

    r_ok = client.get("/api/scan/14399840", auth=("admin", "secret"))
    assert r_ok.status_code == 200


def test_basic_auth_disabled_when_only_one_credential_set(tmp_path: Path) -> None:
    store = OnrcStore(db_path=tmp_path / "auth_partial.db")
    app = create_app(
        scanner=_FakeScanner(store),  # type: ignore[arg-type]
        onrc_store=store,
        auth_username="admin",
        auth_password="",
        rate_limit_enabled=False,
    )
    client = TestClient(app)
    assert client.get("/api/scan/14399840").status_code == 200


def test_rate_limit_scan_and_proxy_ip(tmp_path: Path) -> None:
    store = OnrcStore(db_path=tmp_path / "rl.db")
    app = create_app(
        scanner=_FakeScanner(store),  # type: ignore[arg-type]
        onrc_store=store,
        rate_limit_enabled=True,
        rate_limit_requests=10,
        rate_limit_scan_requests=2,
        rate_limit_window_seconds=60,
        trust_proxy_headers=True,
    )
    client = TestClient(app)

    r1 = client.get("/api/scan/14399840", headers={"X-Forwarded-For": "203.0.113.10, 10.0.0.1"})
    r2 = client.get("/api/scan/14399840", headers={"X-Forwarded-For": "203.0.113.10"})
    r3 = client.get("/api/scan/14399840", headers={"X-Forwarded-For": "203.0.113.10"})

    assert r1.status_code == 200
    assert r1.headers["x-ratelimit-remaining"] == "1"
    assert r2.status_code == 200
    assert r2.headers["x-ratelimit-remaining"] == "0"
    assert r3.status_code == 429
    assert int(r3.headers["retry-after"]) >= 1

    # Alt IP are propria cota
    r_other = client.get("/api/scan/14399840", headers={"X-Forwarded-For": "203.0.113.20"})
    assert r_other.status_code == 200

    # Healthcheck este exceptat de la rate limit
    assert client.get("/api/health", headers={"X-Forwarded-For": "203.0.113.10"}).status_code == 200
