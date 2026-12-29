import asyncio
import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

# Ensure backend root is on sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from app.api.router import api_router
from app.core.config import settings
from app.core.database import AsyncSessionLocal, init_db
from app.services.auth import AuthService

logger = logging.getLogger(__name__)
_GUEST_PURGE_INTERVAL_SECONDS = 900.0  # 15 minutes


async def _periodic_guest_purge() -> None:
    while True:
        await asyncio.sleep(_GUEST_PURGE_INTERVAL_SECONDS)
        try:
            async with AsyncSessionLocal() as session:
                await AuthService.purge_expired_guests(session, force=True)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("Periodic guest purge failed: %s", type(exc).__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    if settings.auth_mode == "local":
        logger.warning(
            "AUTH_MODE=local is active — authentication, RBAC isolation, and rate limiting are disabled. "
            "Use AUTH_MODE=multiuser for any LAN or public deployment."
        )
    async with AsyncSessionLocal() as session:
        await AuthService.bootstrap_admin_if_configured(session)
        await AuthService.purge_expired_guests(session, force=True)
    purge_task = (
        asyncio.create_task(_periodic_guest_purge())
        if settings.auth_mode == "multiuser"
        else None
    )
    try:
        yield
    finally:
        if purge_task is not None:
            purge_task.cancel()
            try:
                await purge_task
            except asyncio.CancelledError:
                pass


def create_app(debug: Optional[bool] = None) -> FastAPI:
    is_debug = settings.debug if debug is None else debug
    application = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="Evidence-first RAG and Multi-Agent Research Workspace",
        lifespan=lifespan,
        docs_url="/docs" if is_debug else None,
        redoc_url="/redoc" if is_debug else None,
        openapi_url="/openapi.json" if is_debug else None,
    )

    allowed_hosts = ["127.0.0.1", "localhost"]
    custom_hosts = os.getenv("ALLOWED_HOSTS", "")
    if custom_hosts:
        allowed_hosts.extend([h.strip() for h in custom_hosts.split(",") if h.strip()])
    if "pytest" in sys.modules:
        allowed_hosts.append("testserver")

    application.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)

    custom_origins = os.getenv("ALLOWED_ORIGINS", "")
    parsed_custom_origins = [
        o.strip().rstrip("/")
        for o in custom_origins.split(",")
        if o.strip() and o.strip() != "*"
    ]
    if parsed_custom_origins and not is_debug:
        allowed_origins = parsed_custom_origins
    else:
        allowed_origins = [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            *parsed_custom_origins,
        ]
    allowed_origins_set = {o.rstrip("/").lower() for o in allowed_origins}

    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "Accept", "Cache-Control"],
        expose_headers=[
            "X-Total-Count",
            "X-Has-More",
            "X-Limit",
            "X-Offset",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "Retry-After",
        ],
    )

    @application.middleware("http")
    async def csrf_origin_guard(request, call_next):
        if (
            request.method in ("POST", "PUT", "PATCH", "DELETE")
            and request.url.path.startswith("/api/")
        ):
            sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
            if sec_fetch_site == "cross-site":
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Cross-site request blocked."},
                )
            origin = (request.headers.get("origin") or "").strip().rstrip("/").lower()
            if origin and origin not in allowed_origins_set:
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Origin not allowed."},
                )
        return await call_next(request)

    @application.middleware("http")
    async def add_security_headers(request, call_next):
        response = await call_next(request)
        rl_headers = getattr(request.state, "rate_limit_headers", None)
        if rl_headers:
            for k, v in rl_headers.items():
                response.headers.setdefault(k, v)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    application.include_router(api_router, prefix="/api")
    return application


app = create_app()

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=settings.debug)
