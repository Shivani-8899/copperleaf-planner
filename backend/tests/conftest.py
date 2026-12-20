"""Test setup. API tests need a PostgreSQL database: set TEST_DATABASE_URL (it is wiped and re-created)."""
import os
import secrets
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TEST_DB = os.getenv("TEST_DATABASE_URL")
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "Test-" + secrets.token_urlsafe(12)

if TEST_DB:
    os.environ["DATABASE_URL"] = TEST_DB
    os.environ["DATABASE_READ_URL"] = ""
    os.environ["JWT_SECRET"] = secrets.token_urlsafe(48)
    os.environ["ADMIN_EMAIL"] = ADMIN_EMAIL
    os.environ["ADMIN_PASSWORD"] = ADMIN_PASSWORD


@pytest.fixture(scope="session")
def client():
    if not TEST_DB:
        pytest.skip("TEST_DATABASE_URL not set")
    import psycopg
    from fastapi.testclient import TestClient

    with psycopg.connect(TEST_DB.replace("postgresql+psycopg://", "postgresql://"), autocommit=True) as conn:
        conn.execute((ROOT.parent / "db" / "schema.sql").read_text())
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def admin_token(client):
    r = client.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]
