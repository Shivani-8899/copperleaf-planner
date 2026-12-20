"""API and security tests (need TEST_DATABASE_URL)."""
from tests.conftest import ADMIN_EMAIL


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_health(client):
    assert client.get("/health/live").json()["status"] == "ok"
    assert client.get("/health/ready").status_code == 200


def test_requires_login(client):
    assert client.get("/api/items").status_code == 401
    assert client.get("/api/items", headers=auth("not-a-token")).status_code == 401


def test_wrong_password_is_rejected(client):
    r = client.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": "wrong-password-1"})
    assert r.status_code == 401


def test_admin_creates_user_and_user_cannot_manage_users(client, admin_token):
    r = client.post("/api/users", headers=auth(admin_token),
                    json={"email": "planner@example.com", "full_name": "Pat Planner",
                          "password": "Planner-pass-123", "role": "user"})
    assert r.status_code == 201, r.text
    login = client.post("/api/auth/login", json={"email": "planner@example.com", "password": "Planner-pass-123"})
    user_token = login.json()["access_token"]
    assert login.json()["user"]["role"] == "user"
    assert client.get("/api/items", headers=auth(user_token)).status_code == 200          # can read
    assert client.get("/api/users", headers=auth(user_token)).status_code == 403          # cannot manage users
    assert client.post("/api/runs", headers=auth(user_token)).status_code == 403          # cannot run forecasts


def test_weak_password_rejected(client, admin_token):
    r = client.post("/api/users", headers=auth(admin_token),
                    json={"email": "weak@example.com", "full_name": "Weak", "password": "short", "role": "user"})
    assert r.status_code == 422


def test_deactivated_user_loses_access(client, admin_token):
    client.post("/api/users", headers=auth(admin_token),
                json={"email": "temp@example.com", "full_name": "Temp", "password": "Temp-pass-1234"})
    tok = client.post("/api/auth/login", json={"email": "temp@example.com", "password": "Temp-pass-1234"}).json()
    users = client.get("/api/users", headers=auth(admin_token)).json()
    uid = next(u["user_id"] for u in users if u["email"] == "temp@example.com")
    assert client.patch(f"/api/users/{uid}", headers=auth(admin_token), json={"is_active": False}).status_code == 200
    assert client.get("/api/items", headers=auth(tok["access_token"])).status_code == 401


def test_lockout_after_repeated_failures(client, admin_token):
    client.post("/api/users", headers=auth(admin_token),
                json={"email": "lock@example.com", "full_name": "Lock", "password": "Lock-pass-1234"})
    for _ in range(5):
        client.post("/api/auth/login", json={"email": "lock@example.com", "password": "bad-password-9"})
    r = client.post("/api/auth/login", json={"email": "lock@example.com", "password": "Lock-pass-1234"})
    assert r.status_code == 423


def test_admin_cannot_demote_self(client, admin_token):
    me = client.get("/api/auth/me", headers=auth(admin_token)).json()
    r = client.patch(f"/api/users/{me['user_id']}", headers=auth(admin_token), json={"role": "user"})
    assert r.status_code == 400


def test_audit_log_records_actions(client, admin_token):
    actions = {a["action"] for a in client.get("/api/users/audit-log", headers=auth(admin_token)).json()}
    assert {"login", "user_created", "login_failed"} <= actions
