"""
Error handling for the API.

Every error leaves the API in the same JSON shape, so the frontend can always show a clear message:

    {"error": {"code": "database_unavailable", "message": "...", "request_id": "3f9c...", "details": [...]}}

Internal details (stack traces, SQL, hostnames) are logged with the request id but never sent to the browser.
"""
from __future__ import annotations

import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError, ProgrammingError
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("copperleaf.errors")

STATUS_CODES = {400: "bad_request", 401: "not_authenticated", 403: "forbidden", 404: "not_found",
                405: "method_not_allowed", 409: "conflict", 422: "invalid_input", 423: "account_locked",
                429: "too_many_requests", 502: "upstream_error", 503: "service_unavailable",
                504: "upstream_timeout"}


class AppError(Exception):
    """An expected failure with a message that is safe to show to the user."""

    def __init__(self, status: int, code: str, message: str, details: list | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details or []


class ConfigError(RuntimeError):
    """Missing or invalid settings. Raised at startup so the problem is obvious in the logs."""


def request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "-")


def error_response(request: Request, status: int, code: str, message: str, details: list | None = None,
                   headers: dict | None = None) -> JSONResponse:
    rid = request_id(request)
    body = {"error": {"code": code, "message": message, "request_id": rid}}
    if details:
        body["error"]["details"] = details
    return JSONResponse(body, status_code=status, headers={**(headers or {}), "X-Request-ID": rid})


def register(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_context(request: Request, call_next):
        # Reuse an incoming id (from nginx/ALB) or create one; it ties browser messages to log lines.
        rid = request.headers.get("X-Request-ID", "")[:64] or uuid.uuid4().hex[:12]
        request.state.request_id = rid
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 - last line of defence; handlers below normally catch first
            log.exception("Unhandled error request_id=%s %s %s", rid, request.method, request.url.path)
            response = error_response(request, 500, "internal_error",
                                      "Something went wrong on our side. Try again, and quote the request id "
                                      "if it keeps happening.")
            del exc
        response.headers["X-Request-ID"] = rid
        ms = (time.perf_counter() - start) * 1000
        if not request.url.path.startswith("/health"):
            log.info("request_id=%s %s %s -> %s in %.0f ms", rid, request.method, request.url.path,
                     response.status_code, ms)
        return response

    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError):
        if exc.status >= 500:
            log.warning("request_id=%s %s: %s", request_id(request), exc.code, exc.message)
        return error_response(request, exc.status, exc.code, exc.message, exc.details)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        message = exc.detail if isinstance(exc.detail, str) else STATUS_CODES.get(exc.status_code, "error")
        if exc.status_code == 404 and message == "Not Found":
            message = f"No such API endpoint: {request.method} {request.url.path}"
        if exc.status_code == 405:
            message = f"{request.method} is not allowed on {request.url.path}"
        return error_response(request, exc.status_code, STATUS_CODES.get(exc.status_code, "error"), message,
                              headers=getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        details = []
        for e in exc.errors():
            field = ".".join(str(p) for p in e.get("loc", []) if p not in ("body", "query", "path"))
            details.append({"field": field or "request", "problem": e.get("msg", "invalid value")})
        summary = "; ".join(f"{d['field']}: {d['problem']}" for d in details[:3])
        return error_response(request, 422, "invalid_input", f"Please check your input. {summary}", details)

    @app.exception_handler(IntegrityError)
    async def integrity_error(request: Request, exc: IntegrityError):
        log.warning("request_id=%s integrity error: %s", request_id(request), exc.orig)
        return error_response(request, 409, "conflict",
                              "That change conflicts with existing data (for example, a duplicate).")

    @app.exception_handler(OperationalError)
    async def database_down(request: Request, exc: OperationalError):
        log.error("request_id=%s database unavailable: %s", request_id(request), str(exc.orig).splitlines()[0]
                  if exc.orig else exc.__class__.__name__)
        return error_response(request, 503, "database_unavailable",
                              "The database is not reachable right now (it may be restarting or failing over). "
                              "Try again in a minute.", headers={"Retry-After": "30"})

    @app.exception_handler(ProgrammingError)
    async def schema_problem(request: Request, exc: ProgrammingError):
        log.error("request_id=%s database schema problem: %s", request_id(request), exc.orig)
        return error_response(request, 503, "database_not_ready",
                              "The database is reachable but not set up yet. Load the data first "
                              "(docker compose run --rm loader).")

    @app.exception_handler(DBAPIError)
    async def other_db_error(request: Request, exc: DBAPIError):
        log.exception("request_id=%s database error", request_id(request))
        return error_response(request, 500, "database_error",
                              "A database error occurred. Quote the request id if it keeps happening.")

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("request_id=%s unhandled %s", request_id(request), exc.__class__.__name__)
        return error_response(request, 500, "internal_error",
                              "Something went wrong on our side. Try again, and quote the request id "
                              "if it keeps happening.")
