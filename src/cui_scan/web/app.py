"""Aplicatie web FastAPI pentru CUI-Scan."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from cui_scan.clients.onrc import (
    OnrcStore,
    download_and_sync_onrc,
    parse_anaf_restante_upload,
    parse_bpi_upload,
)
from cui_scan.config import settings
from cui_scan.models import CompanyReport, OnrcSyncStatus
from cui_scan.services.scanner import CompanyScanner
from cui_scan.web.security import BasicAuthMiddleware, RateLimitMiddleware

STATIC_DIR = Path(__file__).parent / "static"


class SyncCoordinator:
    """Coordoneaza sincronizarea asincrona in fundal a bazei ONRC."""

    def __init__(self, store: OnrcStore) -> None:
        self.store = store
        self.running = False
        self.stage = ""
        self.progress_pct = 0.0
        self.detail = ""
        self.error: str | None = None
        self._task: asyncio.Task[Any] | None = None

    def get_status(self) -> OnrcSyncStatus:
        st = self.store.get_status()
        st.sync_running = self.running
        st.sync_stage = self.stage
        st.sync_progress_pct = self.progress_pct
        st.sync_detail = self.detail
        st.sync_error = self.error
        return st

    def _on_progress(self, stage: str, pct: float, detail: str) -> None:
        self.stage = stage
        self.progress_pct = pct
        self.detail = detail

    def start(self) -> bool:
        if self.running:
            return False
        self.running = True
        self.stage = "init"
        self.progress_pct = 1.0
        self.detail = "Pornire sincronizare ONRC (data.gov.ro)..."
        self.error = None
        self._task = asyncio.create_task(self._run())
        return True

    async def _run(self) -> None:
        try:
            await download_and_sync_onrc(self.store, progress_cb=self._on_progress)
        except Exception as exc:
            self.error = str(exc)
            self.stage = "error"
            self.detail = f"Eroare sincronizare: {exc}"
        finally:
            self.running = False


def create_app(
    *,
    scanner: CompanyScanner | None = None,
    onrc_store: OnrcStore | None = None,
    auth_username: str | None = None,
    auth_password: str | None = None,
    rate_limit_enabled: bool | None = None,
    rate_limit_requests: int | None = None,
    rate_limit_scan_requests: int | None = None,
    rate_limit_window_seconds: int | None = None,
    trust_proxy_headers: bool | None = None,
) -> FastAPI:
    app = FastAPI(
        title="CUI-Scan — Inteligență Corporativă România",
        version="0.1.0",
        description="Agregator date ANAF v9, ANAF Bilant + Altman Z', ONRC/RECOM, BPI si ECRIS portal.just.ro",
    )

    # Ordinea adaugarii conteaza in Starlette (LIFO):
    # RateLimitMiddleware se adauga ultimul ca sa ruleze primul (protectie si la brute-force auth).
    effective_user = settings.auth_username if auth_username is None else auth_username
    effective_pass = settings.auth_password if auth_password is None else auth_password
    app.add_middleware(
        BasicAuthMiddleware,
        username=effective_user,
        password=effective_pass,
    )
    app.add_middleware(
        RateLimitMiddleware,
        enabled=settings.rate_limit_enabled if rate_limit_enabled is None else rate_limit_enabled,
        max_requests=settings.rate_limit_requests if rate_limit_requests is None else rate_limit_requests,
        max_scan_requests=(
            settings.rate_limit_scan_requests
            if rate_limit_scan_requests is None
            else rate_limit_scan_requests
        ),
        window_seconds=(
            settings.rate_limit_window_seconds
            if rate_limit_window_seconds is None
            else rate_limit_window_seconds
        ),
        trust_proxy_headers=(
            settings.trust_proxy_headers if trust_proxy_headers is None else trust_proxy_headers
        ),
    )

    store = onrc_store or (scanner.onrc if scanner else OnrcStore())
    active_scanner = scanner or CompanyScanner(onrc_store=store)
    sync_coord = SyncCoordinator(store)

    app.state.scanner = active_scanner
    app.state.store = store
    app.state.sync_coord = sync_coord

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "cui-scan"}

    @app.get("/api/scan/{cui}", response_model=CompanyReport)
    async def scan_cui(cui: str) -> CompanyReport:
        try:
            return await active_scanner.scan(cui)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/onrc/status", response_model=OnrcSyncStatus)
    async def onrc_status() -> OnrcSyncStatus:
        return sync_coord.get_status()

    @app.post("/api/onrc/sync", response_model=OnrcSyncStatus)
    async def start_onrc_sync() -> OnrcSyncStatus:
        sync_coord.start()
        return sync_coord.get_status()

    @app.post("/api/bpi/import")
    async def import_bpi(file: UploadFile = File(...)) -> dict[str, Any]:
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Fișierul încărcat este gol.")
        try:
            notices = parse_bpi_upload(file.filename or "bpi.txt", content)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Nu s-a putut parsa extrasul BPI: {exc}") from exc

        inserted = store.add_bpi_notices(notices)
        return {
            "imported": inserted,
            "filename": file.filename,
            "notices": [n.model_dump() for n in notices[:20]],
        }

    @app.post("/api/anaf/restante/import")
    async def import_anaf_restante(file: UploadFile = File(...)) -> dict[str, Any]:
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Fișierul încărcat este gol.")
        try:
            records = parse_anaf_restante_upload(file.filename or "restante.csv", content)
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Nu s-a putut parsa lista ANAF restanțe: {exc}",
            ) from exc

        inserted = store.add_anaf_restante(records)
        return {
            "imported": inserted,
            "filename": file.filename,
            "records": [r.model_dump() for r in records[:20]],
        }

    return app


app = create_app()
