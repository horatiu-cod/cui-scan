"""Middleware de securitate pentru CUI-Scan: HTTP Basic Auth si Rate Limiting."""

from __future__ import annotations

import base64
import binascii
import math
import secrets
import time
from collections import deque

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

EXEMPT_AUTH_PATHS = frozenset({"/api/health"})
EXEMPT_RATE_LIMIT_PATHS = frozenset({"/api/health"})
EXEMPT_RATE_LIMIT_PREFIXES = ("/static/",)


def _extract_client_ip(request: Request, *, trust_proxy_headers: bool) -> str:
    if trust_proxy_headers:
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            first_ip = forwarded_for.split(",", 1)[0].strip()
            if first_ip:
                return first_ip
        real_ip = request.headers.get("x-real-ip")
        if real_ip and real_ip.strip():
            return real_ip.strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class BasicAuthMiddleware(BaseHTTPMiddleware):
    """Protejeaza aplicatia prin HTTP Basic Auth atunci cand credentialele sunt configurate."""

    def __init__(
        self,
        app: object,
        *,
        username: str | None = None,
        password: str | None = None,
        exempt_paths: frozenset[str] = EXEMPT_AUTH_PATHS,
    ) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._enabled = bool(username and password)
        self._username = (username or "").encode("utf-8")
        self._password = (password or "").encode("utf-8")
        self._exempt_paths = exempt_paths

    @property
    def enabled(self) -> bool:
        return self._enabled

    def _unauthorized(self) -> JSONResponse:
        return JSONResponse(
            status_code=401,
            content={"detail": "Autentificare necesară."},
            headers={"WWW-Authenticate": 'Basic realm="CUI-Scan", charset="UTF-8"'},
        )

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if not self._enabled or request.url.path in self._exempt_paths:
            return await call_next(request)

        auth_header = request.headers.get("authorization", "")
        scheme, _, encoded = auth_header.partition(" ")
        if scheme.lower() != "basic" or not encoded:
            return self._unauthorized()

        try:
            decoded = base64.b64decode(encoded.strip(), validate=True)
            provided_user, sep, provided_pass = decoded.partition(b":")
        except (binascii.Error, ValueError):
            return self._unauthorized()

        if not sep:
            return self._unauthorized()

        user_ok = secrets.compare_digest(provided_user, self._username)
        pass_ok = secrets.compare_digest(provided_pass, self._password)
        if not (user_ok and pass_ok):
            return self._unauthorized()

        return await call_next(request)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Limiter in-memory de tip sliding window per IP pentru prevenirea scraping-ului."""

    def __init__(
        self,
        app: object,
        *,
        enabled: bool = True,
        max_requests: int = 60,
        max_scan_requests: int = 15,
        window_seconds: int = 60,
        trust_proxy_headers: bool = True,
    ) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._enabled = enabled
        self._max_requests = max(1, max_requests)
        self._max_scan_requests = max(1, max_scan_requests)
        self._window = float(max(1, window_seconds))
        self._trust_proxy_headers = trust_proxy_headers
        self._buckets: dict[tuple[str, str], deque[float]] = {}
        self._last_prune: float = 0.0

    def _prune_stale(self, now: float) -> None:
        if now - self._last_prune < self._window:
            return
        cutoff = now - self._window
        stale_keys = [key for key, dq in self._buckets.items() if not dq or dq[-1] <= cutoff]
        for key in stale_keys:
            del self._buckets[key]
        self._last_prune = now

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if (
            not self._enabled
            or path in EXEMPT_RATE_LIMIT_PATHS
            or path.startswith(EXEMPT_RATE_LIMIT_PREFIXES)
        ):
            return await call_next(request)

        now = time.monotonic()
        self._prune_stale(now)

        ip = _extract_client_ip(request, trust_proxy_headers=self._trust_proxy_headers)
        if path.startswith("/api/scan/"):
            bucket_name = "scan"
            limit = self._max_scan_requests
        else:
            bucket_name = "default"
            limit = self._max_requests

        key = (bucket_name, ip)
        dq = self._buckets.setdefault(key, deque())
        cutoff = now - self._window
        while dq and dq[0] <= cutoff:
            dq.popleft()

        if len(dq) >= limit:
            retry_after = max(1, math.ceil(self._window - (now - dq[0])))
            return JSONResponse(
                status_code=429,
                content={"detail": "Prea multe cereri. Încearcă din nou mai târziu."},
                headers={"Retry-After": str(retry_after)},
            )

        dq.append(now)
        response = await call_next(request)
        remaining = max(0, limit - len(dq))
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response
