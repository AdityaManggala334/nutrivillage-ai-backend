"""Entry point FastAPI NutriVillage AI — FR-01 (Auth) + profil petugas SPPG MBG."""

import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import Base, engine, get_db
from app.services.siskaperbapo import scheduler_loop

# Impor model agar seluruh tabel terdaftar pada Base.metadata.
from app.models import SppgOfficer, User  # noqa: F401
from app.routers import (
    account,
    ai,
    auth,
    content,
    history,
    impor,
    lapangan,
    market,
    market_prices,
    master,
    planning,
    profile,
    recipes,
    recommendations,
    schools,
    sppg_documents,
    users,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Gagal cepat bila konfigurasi produksi belum aman (JWT_SECRET default, dsb).
    settings.validate_production()
    # Tabel dibuat otomatis bila belum ada (idempoten). Database dibuat oleh
    # scripts/init_db.py karena CREATE DATABASE tidak bisa via create_all.
    Base.metadata.create_all(bind=engine)
    scheduler_task: asyncio.Task | None = None
    if settings.scraper_enabled:
        scheduler_task = asyncio.create_task(scheduler_loop())
    try:
        yield
    finally:
        if scheduler_task is not None:
            scheduler_task.cancel()
            with suppress(asyncio.CancelledError):
                await scheduler_task


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description=(
        "Backend NutriVillage AI. Fase ini mencakup autentikasi dan registrasi "
        "masyarakat umum serta petugas SPPG MBG."
    ),
    lifespan=lifespan,
    # Dokumentasi API ditutup di produksi: isinya peta lengkap seluruh endpoint
    # dan skema data, yang tidak perlu dibaca pihak luar (S-03).
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)


@app.middleware("http")
async def header_keamanan(request, call_next):
    """Header dasar untuk membatasi klik-jacking, sniffing MIME, dan embedding."""
    respons = await call_next(request)
    respons.headers["X-Content-Type-Options"] = "nosniff"
    respons.headers["X-Frame-Options"] = "DENY"
    respons.headers["Referrer-Policy"] = "no-referrer"
    respons.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return respons

_SENSITIVE_VALIDATION_FIELDS = {
    "password", "current_password", "new_password", "confirm_password",
    "refresh_token", "token", "api_key", "secret",
}


@app.exception_handler(RequestValidationError)
async def validasi_aman(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Kembalikan 422 tanpa menggemakan nilai field sensitif (password/token)."""
    errors = []
    for error in exc.errors():
        item = dict(error)
        loc = [str(part).lower() for part in item.get("loc", ())]
        if any(part in _SENSITIVE_VALIDATION_FIELDS for part in loc):
            item.pop("input", None)
        errors.append(item)
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)

app.include_router(auth.router, prefix=settings.api_prefix)
app.include_router(account.router, prefix=settings.api_prefix)
app.include_router(sppg_documents.router, prefix=settings.api_prefix)
app.include_router(users.router, prefix=settings.api_prefix)
app.include_router(schools.router, prefix=settings.api_prefix)
app.include_router(master.router, prefix=settings.api_prefix)
app.include_router(market.router, prefix=settings.api_prefix)
app.include_router(market_prices.router, prefix=settings.api_prefix)
app.include_router(content.router, prefix=settings.api_prefix)
app.include_router(profile.router, prefix=settings.api_prefix)
app.include_router(recipes.router, prefix=settings.api_prefix)
app.include_router(history.router, prefix=settings.api_prefix)
app.include_router(planning.router, prefix=settings.api_prefix)
app.include_router(ai.router, prefix=settings.api_prefix)
app.include_router(recommendations.router, prefix=settings.api_prefix)
app.include_router(impor.router, prefix=settings.api_prefix)
app.include_router(lapangan.router, prefix=settings.api_prefix)


@app.api_route("/health", methods=["GET", "HEAD"], tags=["meta"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": settings.app_name}


@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
def root() -> dict[str, str]:
    return {"status": "ok", "service": settings.app_name, "health": "/health"}


@app.get("/ready", tags=["meta"])
def ready(db: Session = Depends(get_db)) -> dict[str, str]:
    """Readiness check: pastikan database dapat dijangkau tanpa membocorkan detail."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - detail internal tidak dikirim ke klien
        raise HTTPException(
            status_code=503, detail="Database belum siap."
        ) from exc
    return {"status": "ready", "database": "ok"}
