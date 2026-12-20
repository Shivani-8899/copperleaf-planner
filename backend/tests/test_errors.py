"""Error handling: every failure returns the same JSON shape with a request id and no internal details."""
from contextlib import contextmanager

import pandas as pd
import pytest
from sqlalchemy.exc import OperationalError

from tests.conftest import ADMIN_EMAIL


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def assert_error_shape(r, status, code):
    assert r.status_code == status, r.text
    err = r.json()["error"]
    assert err["code"] == code and err["message"] and err["request_id"]
    assert r.headers["X-Request-ID"] == err["request_id"]
    return err


def test_unknown_api_route_returns_json_404(client):
    err = assert_error_shape(client.get("/api/does-not-exist"), 404, "not_found")
    assert "/api/does-not-exist" in err["message"]


def test_validation_errors_name_the_field(client):
    err = assert_error_shape(client.post("/api/auth/login", json={"email": "not-an-email"}), 422, "invalid_input")
    fields = {d["field"] for d in err["details"]}
    assert {"email", "password"} <= fields


def test_unknown_item_is_a_clear_404(client, admin_token):
    err = assert_error_shape(client.get("/api/forecast?item_id=NOPE", headers=auth(admin_token)), 404, "not_found")
    assert "NOPE" in err["message"]


def test_no_forecast_run_yet_explains_next_step(client, admin_token):
    err = assert_error_shape(client.get("/api/scorecard", headers=auth(admin_token)), 404, "not_found")
    assert "admin can start one" in err["message"]


def test_request_id_is_echoed(client):
    r = client.get("/health/live", headers={"X-Request-ID": "abc123"})
    assert r.headers["X-Request-ID"] == "abc123"


def test_database_down_returns_503_with_retry_hint(client, admin_token, monkeypatch):
    from app.routers import planning

    @contextmanager
    def broken():
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))
        yield  # pragma: no cover

    monkeypatch.setattr(planning.db, "read", broken)
    r = client.get("/api/runs", headers=auth(admin_token))
    err = assert_error_shape(r, 503, "database_unavailable")
    assert r.headers["Retry-After"] == "30"
    assert "connection refused" not in err["message"]          # internal detail is not leaked


def test_unexpected_error_is_500_without_internals(admin_token):
    from fastapi.testclient import TestClient

    from app.main import app

    async def boom():
        raise RuntimeError("secret internal detail")

    app.add_api_route("/api/_test_boom", boom)
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get("/api/_test_boom")
    err = assert_error_shape(r, 500, "internal_error")
    assert "secret internal detail" not in r.text and "Traceback" not in r.text
    assert err["request_id"]


def test_ai_errors_reach_the_admin_as_messages(client, admin_token, monkeypatch):
    from app.errors import AppError
    from app.routers import planning

    monkeypatch.setattr(planning, "_latest_run", lambda conn: 1)

    def fail(conn, run_id):
        raise AppError(502, "ai_auth_failed", "The Claude API key was rejected. Check ANTHROPIC_API_KEY.")

    monkeypatch.setattr(planning.ai_summary, "generate", fail)
    err = assert_error_shape(client.post("/api/summaries", headers=auth(admin_token)), 502, "ai_auth_failed")
    assert "ANTHROPIC_API_KEY" in err["message"]


def test_config_problems_are_detected():
    from app.config import Settings

    s = Settings(jwt_secret="short", database_url="mysql://x")
    problems = " ".join(s.problems())
    assert "JWT_SECRET" in problems and "DATABASE_URL" in problems


def test_pipeline_refuses_empty_data():
    from app.services import forecasting as fc
    from app.services.pipeline import DataProblem, validate_inputs

    empty = pd.DataFrame(columns=["date", "item_id"])
    f = fc.Frames(sales=empty, calendar=empty, promotions=empty, menu=pd.DataFrame({"item_id": ["I01"]}),
                  true_demand=empty, bom=pd.DataFrame(columns=["item_id"]), ingredients=empty, inventory=empty,
                  locations=empty)
    with pytest.raises(DataProblem, match="no sales history"):
        validate_inputs(f)
