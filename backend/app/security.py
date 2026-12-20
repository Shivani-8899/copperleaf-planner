"""Password hashing (bcrypt), JWT tokens and role checks."""
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text

from .config import settings
from .database import db
from .errors import AppError

ALGORITHM = "HS256"
bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def validate_password_strength(password: str) -> None:
    if len(password) < settings.min_password_length:
        raise HTTPException(422,
                            f"Password must be at least {settings.min_password_length} characters")
    if password.isalpha() or password.isdigit():
        raise HTTPException(422,
                            "Password must mix letters with numbers or symbols")


def _secret() -> str:
    if not settings.jwt_secret or len(settings.jwt_secret) < 32:
        raise AppError(500, "server_misconfigured", "Sign-in is not configured on the server (JWT_SECRET). "
                                                    "Ask the administrator to check the settings.")
    return settings.jwt_secret


def create_token(user_id: int, role: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "role": role, "iat": now,
               "exp": now + timedelta(minutes=settings.jwt_expire_minutes)}
    return jwt.encode(payload, _secret(), algorithm=ALGORITHM)


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated",
                                 headers={"WWW-Authenticate": "Bearer"})
    if creds is None:
        raise unauthorized
    try:
        payload = jwt.decode(creds.credentials, _secret(), algorithms=[ALGORITHM])
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise unauthorized
    # Role and active flag are re-read from the database so a demoted or disabled user loses access at once.
    with db.read() as conn:
        row = conn.execute(text("SELECT user_id, email, full_name, role, is_active FROM app.users WHERE user_id = :u"),
                           {"u": user_id}).mappings().first()
    if row is None or not row["is_active"]:
        raise unauthorized
    return dict(row)


def require_admin(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin role required")
    return user
