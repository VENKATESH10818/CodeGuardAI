import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.requests import Request

from app.api.routes import router
from app.middleware import RateLimitMiddleware, RequestContextMiddleware
from app.services.auth_service import _data_dir

ENVIRONMENT = os.getenv("CODEGUARD_ENV", "development").lower()
JWT_SECRET = os.getenv("CODEGUARD_JWT_SECRET", "").strip()
if ENVIRONMENT == "production" and len(JWT_SECRET) < 32:
    raise RuntimeError("CODEGUARD_JWT_SECRET must contain at least 32 characters in production.")

configured_origins = os.getenv("CODEGUARD_CORS_ORIGINS", "").strip()
allow_origins = [
    origin.strip()
    for origin in configured_origins.split(",")
    if origin.strip()
] if configured_origins else [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5174",
]

app = FastAPI(title="CodeGuard AI", version="2.0.0",
              description="Production-oriented repository analysis and sandboxed verification.")
app.add_middleware(RequestContextMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(router)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exception: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={"detail": "An unexpected server error occurred."},
        headers={"X-Request-ID": request.headers.get("x-request-id", "")},
    )


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "CodeGuard AI"}


@app.get("/api/ready")
def readiness() -> dict[str, str]:
    data_dir = _data_dir()
    probe = data_dir / ".readiness-probe"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except OSError:
        return JSONResponse(status_code=503, content={
            "status": "not_ready",
            "service": "CodeGuard AI",
        })
    return {"status": "ready", "service": "CodeGuard AI"}
