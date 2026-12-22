import logging
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .config import settings
from .db import Base, SessionLocal, engine
from . import models  # noqa: F401 - register models before create_all
from .routers import plans, users, tasks, goals_chat_dashboard

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("ai_planner")
_request_log: dict[str, deque[float]] = defaultdict(deque)


def _rate_limited(key: str, now: float) -> bool:
    window = _request_log[key]
    while window and now - window[0] >= 60:
        window.popleft()
    if len(window) >= settings.rate_limit_per_minute:
        return True
    window.append(now)
    return False


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Production schema changes are an explicit Alembic release step. Local
    # SQLite still bootstraps automatically for development and tests.
    if settings.app_env != "production":
        Base.metadata.create_all(bind=engine)
    yield


_prod = settings.app_env == "production"  # docs/openapi leak the full API shape; dev-only
app = FastAPI(title=settings.app_name, version=settings.app_version, lifespan=lifespan,
              docs_url=None if _prod else "/docs",
              redoc_url=None if _prod else "/redoc",
              openapi_url=None if _prod else "/openapi.json")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def security_and_logging(request: Request, call_next):
    started = time.perf_counter()
    client = request.client.host if request.client else "unknown"
    identity = request.headers.get("authorization", client)
    if _rate_limited(f"{client}:{identity[:24]}", started):
        return JSONResponse(
            status_code=429,
            content={"detail": "Too many requests; please retry shortly"},
            headers={"Retry-After": "60"},
        )
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    if settings.app_env == "production":
        # HSTS only makes sense over HTTPS; in dev (localhost http) it is
        # ignored by browsers but pointless, so gate it on production.
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    elapsed_ms = (time.perf_counter() - started) * 1000
    log.info("%s %s -> %s %.1fms", request.method, request.url.path, response.status_code, elapsed_ms)
    return response


app.include_router(users.router)
app.include_router(tasks.router)
app.include_router(plans.router)
app.include_router(goals_chat_dashboard.goals_router)
app.include_router(goals_chat_dashboard.chat_router)
app.include_router(goals_chat_dashboard.dash_router)


@app.get("/meta")
def meta():
    """Return safe public build metadata for clients and status pages.
    NOTE: This endpoint MUST strictly return only non-sensitive public metadata.
    """
    return {"name": settings.app_name, "version": settings.app_version}


@app.get("/health")
def health():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        database = "ok"
    except Exception:
        database = "unavailable"
    return {
        "status": "ok" if database == "ok" else "degraded",
        "database": database,
        "environment": settings.app_env,
    }
