"""
Database access with read/write splitting and failover.

- Writes always go to the primary (DATABASE_URL). On AWS RDS Multi-AZ the primary endpoint's DNS
  moves to the standby automatically during a failover; `with_retry` re-tries brief connection drops.
- Reads go to the read replica (DATABASE_READ_URL) when configured. If the replica is unreachable,
  reads fall back to the primary and the replica is skipped for READER_RETRY_AFTER_S seconds.
"""
import logging
import time
from contextlib import contextmanager
from typing import Callable, Iterator, TypeVar

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError, OperationalError

from .config import settings

log = logging.getLogger("copperleaf.db")
T = TypeVar("T")


def _normalize(url: str) -> str:
    return url.replace("postgresql://", "postgresql+psycopg://", 1) if url.startswith("postgresql://") else url


def _make_engine(url: str) -> Engine:
    return create_engine(
        _normalize(url),
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_pool_size,
        pool_pre_ping=True,          # drops dead connections after a failover
        pool_recycle=1800,
        connect_args={"connect_timeout": settings.db_connect_timeout_s},
    )


class Database:
    def __init__(self, writer_url: str, reader_url: str = ""):
        self.writer = _make_engine(writer_url)
        self.reader = _make_engine(reader_url) if reader_url else None
        self._reader_down_until = 0.0

    # ---- connections
    @contextmanager
    def write(self) -> Iterator[Connection]:
        with self.writer.begin() as conn:
            yield conn

    @contextmanager
    def read(self) -> Iterator[Connection]:
        if self.reader is not None and time.monotonic() >= self._reader_down_until:
            try:
                conn = self.reader.connect()
            except (OperationalError, DBAPIError) as exc:
                self._reader_down_until = time.monotonic() + settings.reader_retry_after_s
                log.warning("Read replica unavailable, falling back to primary: %s", exc.__class__.__name__)
            else:
                try:
                    yield conn
                finally:
                    conn.close()
                return
        with self.writer.connect() as conn:
            yield conn

    @property
    def reader_in_use(self) -> bool:
        return self.reader is not None and time.monotonic() >= self._reader_down_until

    # ---- health
    def check(self) -> dict:
        status = {"writer": _ping(self.writer)}
        status["reader"] = _ping(self.reader) if self.reader is not None else "not_configured"
        return status


def _ping(engine: Engine) -> str:
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        return "ok"
    except Exception:  # noqa: BLE001 - health check reports any failure
        return "down"


def with_retry(fn: Callable[[], T], attempts: int = 3, base_delay_s: float = 0.5) -> T:
    """Retry a unit of work on connection-level errors (e.g. during a Multi-AZ failover)."""
    for i in range(attempts):
        try:
            return fn()
        except OperationalError:
            if i == attempts - 1:
                raise
            delay = base_delay_s * (2 ** i)
            log.warning("Database connection error, retrying in %.1fs (attempt %d/%d)", delay, i + 2, attempts)
            time.sleep(delay)
    raise RuntimeError("unreachable")


db = Database(settings.database_url, settings.database_read_url)
