"""Copperleaf demand planning API."""
import logging
import os
import socket
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from . import errors
from .config import settings
from .database import db
from .errors import ConfigError
from .routers import auth, planning, users
from .security import hash_password

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("copperleaf")



def check_config() -> None:
    problems = settings.problems()
    if problems:
        for p in problems:
            log.error("CONFIG: %s", p)
        raise ConfigError("Invalid configuration: " + " | ".join(problems))


def wait_for_database(attempts: int = 30, delay_s: float = 2.0) -> None:
    """On a fresh `docker compose up` the database may still be starting: wait instead of crashing."""
    for i in range(1, attempts + 1):
        status = db.check()
        if status["writer"] == "ok":
            if status["reader"] == "down":
                log.warning("Read replica not reachable yet; reads will use the primary until it is.")
            return
        log.warning("Waiting for the database (%d/%d)...", i, attempts)
        time.sleep(delay_s)
    log.error("Database still unreachable after %d attempts. Starting anyway; requests will return 503 "
              "until it is back. Check DATABASE_URL and that PostgreSQL is running.", attempts)


@asynccontextmanager
async def lifespan(_app):
    check_config()
    wait_for_database(int(os.getenv("DB_WAIT_ATTEMPTS", "30")))
    bootstrap_admin()
    close_interrupted_runs()
    yield


app = FastAPI(title="Copperleaf Demand Planner API", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=False,
                   allow_methods=["GET", "POST", "PATCH"], allow_headers=["Authorization", "Content-Type"])
errors.register(app)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(planning.router)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Served-By"] = socket.gethostname()   # shows which instance answered (load-balancing demo)
    return response


def bootstrap_admin() -> None:
    """Create the first admin from ADMIN_EMAIL / ADMIN_PASSWORD if no users exist yet."""
    if not (settings.bootstrap_admin_email and settings.bootstrap_admin_password):
        return
    try:
        with db.write() as conn:
            if conn.execute(text("SELECT COUNT(*) FROM app.users")).scalar_one() == 0:
                conn.execute(text("INSERT INTO app.users (email, full_name, password_hash, role) "
                                  "VALUES (:e, 'Administrator', :h, 'admin')"),
                             {"e": settings.bootstrap_admin_email.lower(),
                              "h": hash_password(settings.bootstrap_admin_password)})
                log.info("Bootstrap admin created: %s", settings.bootstrap_admin_email)
    except Exception as exc:  # noqa: BLE001 - schema may not be loaded yet
        log.warning("Admin bootstrap skipped (%s). If the data is not loaded yet, run the loader, then restart "
                    "the backend.", exc.__class__.__name__)


def close_interrupted_runs() -> None:
    """A run still 'running' after 30 minutes was cut off by a restart: mark it failed so a new one can start."""
    try:
        with db.write() as conn:
            n = conn.execute(text("UPDATE app.forecast_runs SET status='failed', finished_at=now(), "
                                  "error_message='Interrupted (server restarted during the run). Start a new run.' "
                                  "WHERE status='running' AND created_at < now() - interval '30 minutes'")).rowcount
        if n:
            log.warning("Marked %d interrupted forecast run(s) as failed", n)
    except Exception as exc:  # noqa: BLE001 - schema may not exist yet
        log.debug("Skipped interrupted-run check: %s", exc.__class__.__name__)


@app.get("/health/live", tags=["health"])
def live():
    """Process is up. Used by the load balancer to route traffic."""
    return {"status": "ok", "instance": socket.gethostname()}


@app.get("/health/ready", tags=["health"])
def ready():
    """Ready = primary reachable. A down replica is reported as degraded but still serves (reads fall back)."""
    s = db.check()
    if s["writer"] != "ok":
        return JSONResponse({"status": "unavailable", **s}, status_code=503)
    status_word = "degraded" if s["reader"] == "down" else "ok"
    return {"status": status_word, **s, "instance": socket.gethostname()}
