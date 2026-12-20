from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import text

from ..audit import audit
from ..config import settings
from ..database import db
from ..security import create_token, current_user, hash_password, validate_password_strength, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class PasswordChangeIn(BaseModel):
    current_password: str
    new_password: str


@router.post("/login")
def login(body: LoginIn, request: Request):
    email = body.email.lower()
    with db.write() as conn:
        u = conn.execute(text("SELECT * FROM app.users WHERE email=:e"), {"e": email}).mappings().first()
    generic = HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    if u is None or not u["is_active"]:
        verify_password(body.password, "$2b$12$" + "x" * 53)   # equal timing whether or not the user exists
        audit(None, "login_failed", email=email, ip=request.client.host if request.client else None)
        raise generic
    now = datetime.now(timezone.utc)
    if u["locked_until"] and u["locked_until"] > now:
        raise HTTPException(status.HTTP_423_LOCKED, "Account temporarily locked after failed attempts. Try later.")
    if not verify_password(body.password, u["password_hash"]):
        attempts = u["failed_attempts"] + 1
        lock = now + timedelta(minutes=settings.lockout_minutes) if attempts >= settings.max_failed_logins else None
        with db.write() as conn:
            conn.execute(text("UPDATE app.users SET failed_attempts=:a, locked_until=:l WHERE user_id=:u"),
                         {"a": 0 if lock else attempts, "l": lock, "u": u["user_id"]})
        audit(u["user_id"], "login_failed", locked=bool(lock))
        raise generic
    with db.write() as conn:
        conn.execute(text("UPDATE app.users SET failed_attempts=0, locked_until=NULL, last_login_at=now() "
                          "WHERE user_id=:u"), {"u": u["user_id"]})
    audit(u["user_id"], "login")
    return {"access_token": create_token(u["user_id"], u["role"]), "token_type": "bearer",
            "user": {"user_id": u["user_id"], "email": u["email"], "full_name": u["full_name"], "role": u["role"]}}


@router.get("/me")
def me(user: dict = Depends(current_user)):
    return user


@router.post("/change-password")
def change_password(body: PasswordChangeIn, user: dict = Depends(current_user)):
    with db.write() as conn:
        h = conn.execute(text("SELECT password_hash FROM app.users WHERE user_id=:u"),
                         {"u": user["user_id"]}).scalar_one()
        if not verify_password(body.current_password, h):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
        validate_password_strength(body.new_password)
        conn.execute(text("UPDATE app.users SET password_hash=:h WHERE user_id=:u"),
                     {"h": hash_password(body.new_password), "u": user["user_id"]})
    audit(user["user_id"], "password_changed")
    return {"ok": True}
