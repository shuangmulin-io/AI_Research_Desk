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
from app.core.database import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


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

    allowed_origins = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    custom_origins = os.getenv("ALLOWED_ORIGINS", "")
    if custom_origins:
        allowed_origins.extend(
            [
                o.strip().rstrip("/")
                for o in custom_origins.split(",")
                if o.strip() and o.strip() != "*"
            ]
        )
    allowed_origins_set = {o.rstrip("/").lower() for o in allowed_origins}

    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "Accept", "Cache-Control"],
        expose_headers=["X-Total-Count", "X-Has-More", "X-Limit", "X-Offset"],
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
