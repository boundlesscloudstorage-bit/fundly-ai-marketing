"""Shared-secret protection for the API when it is hosted on the internet.

With API_ACCESS_KEY unset (local development) nothing changes. When it is set,
every route except the ones listed below needs the key in an
`X-Api-Key: <key>` header (or `Authorization: Bearer <key>`).

Open on purpose:
- /health, so the host can check the app is up;
- /api/x/callback, because X sends the person's browser there with a single-use,
  expiring `state` the app verifies itself;
- OPTIONS requests (browser preflight).
"""

from __future__ import annotations

import hmac
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

OPEN_PATHS = {"/health", "/api/x/callback"}


def configured_key() -> str:
    return os.getenv("API_ACCESS_KEY", "").strip()


def _presented_key(request: Request) -> str:
    header = request.headers.get("x-api-key", "").strip()
    if header:
        return header
    authorization = request.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def install_access_control(application: FastAPI) -> None:
    key = configured_key()
    if not key:
        return

    @application.middleware("http")
    async def require_access_key(request: Request, call_next):
        if request.method == "OPTIONS" or request.url.path in OPEN_PATHS:
            return await call_next(request)
        presented = _presented_key(request)
        if not presented or not hmac.compare_digest(presented.encode(), key.encode()):
            return JSONResponse(status_code=401, content={"detail": "This API needs a valid access key."})
        return await call_next(request)
