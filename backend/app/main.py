import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from app.core.config import settings
from app.core.database import engine, Base, run_db_migrations
from app.api.v1.router import api_router
from app.models import entities  # Ensure models are imported for metadata creation

# Create tables and run non-destructive schema migrations
Base.metadata.create_all(bind=engine)
run_db_migrations(engine)

from app.services.geo_service import init_geo_places_cache
init_geo_places_cache(engine)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Safe startup recovery for uncompleted/crashed scans
    is_test = bool(os.environ.get("PYTEST_CURRENT_TEST"))
    try:
        if not is_test:
            from app.core.database import SessionLocal
            from app.services.scan_service import recover_stale_scans
            with SessionLocal() as db_session:
                recover_stale_scans(db_session)
    except Exception:
        pass

    if not is_test:
        try:
            from app.services.proactive_monitor_service import start_proactive_monitor
            start_proactive_monitor()
        except Exception:
            pass
        try:
            import threading
            def _warm_dashboard():
                try:
                    from app.core.database import SessionLocal
                    from app.models.entities import User
                    from app.services.media_service import get_dashboard_stats
                    with SessionLocal() as db_warm:
                        for (uid,) in db_warm.query(User.id).all():
                            get_dashboard_stats(db_warm, uid)
                except Exception:
                    pass
            threading.Thread(target=_warm_dashboard, daemon=True).start()
        except Exception:
            pass

    yield

    if not is_test:
        try:
            from app.services.proactive_monitor_service import stop_proactive_monitor
            stop_proactive_monitor()
        except Exception:
            pass
        if settings.DATABASE_URL.startswith("sqlite") and ":memory:" not in settings.DATABASE_URL:
            try:
                with engine.connect() as _ckpt_conn:
                    _ckpt_conn.exec_driver_sql("PRAGMA wal_checkpoint(PASSIVE)")
            except Exception:
                pass

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Backend centralizzato per Personal Media Manager",
    lifespan=lifespan,
    docs_url="/docs" if settings.ENABLE_API_DOCS else None,
    redoc_url="/redoc" if settings.ENABLE_API_DOCS else None,
    openapi_url="/openapi.json" if settings.ENABLE_API_DOCS else None,
)

# Security headers middleware (for self-hosted mode without Nginx reverse proxy)
@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response

# CORS Middleware (restricted in production; private-range regex only for local dev)
_cors_regex = (
    None
    if settings.ENV == "production"
    else r"^https?://(localhost|127\.0\.0\.1|192\.168\.(?:25[0-5]|2[0-4]\d|1?\d?\d)\.(?:25[0-5]|2[0-4]\d|1?\d?\d)|10\.(?:25[0-5]|2[0-4]\d|1?\d?\d)\.(?:25[0-5]|2[0-4]\d|1?\d?\d)\.(?:25[0-5]|2[0-4]\d|1?\d?\d))(:\d{1,5})?$"
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_origin_regex=_cors_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["X-Total-Count"],
)

# Mount API routers
app.include_router(api_router, prefix=settings.API_V1_STR)

@app.get("/health", tags=["Health"])
def healthcheck():
    return {
        "status": "healthy",
        "project": settings.PROJECT_NAME,
        "version": settings.VERSION
    }

# Self-contained SPA serving: serve frontend/dist directly when built
_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
_FRONTEND_DIST = os.path.join(_PROJECT_ROOT, "frontend", "dist")
_FRONTEND_ASSETS = os.path.join(_FRONTEND_DIST, "assets")

if os.path.isdir(_FRONTEND_DIST):
    if os.path.isdir(_FRONTEND_ASSETS):
        app.mount("/assets", StaticFiles(directory=_FRONTEND_ASSETS), name="frontend_assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str):
        if full_path.startswith(("api/", "docs", "openapi.json", "redoc", "health")):
            raise HTTPException(status_code=404, detail="Not Found")

        real_dist = os.path.realpath(_FRONTEND_DIST)
        candidate = os.path.realpath(os.path.join(real_dist, full_path)) if full_path else None
        if candidate and os.path.commonpath([real_dist, candidate]) == real_dist and os.path.isfile(candidate):
            return FileResponse(candidate)

        index_file = os.path.join(real_dist, "index.html")
        if os.path.isfile(index_file):
            return FileResponse(index_file)
        raise HTTPException(status_code=404, detail="Frontend build non trovato")
