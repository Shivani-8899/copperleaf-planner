"""User management (admin only)."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from ..audit import audit
from ..database import db
from ..security import hash_password, require_admin, validate_password_strength

router = APIRouter(prefix="/api/users", tags=["users"])
Role = Literal["admin", "user"]


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str
    password: str
    role: Role = "user"


class UserUpdate(BaseModel):
    full_name: str | None = None
    role: Role | None = None
    is_active: bool | None = None
    password: str | None = None


@router.get("")
def list_users(admin: dict = Depends(require_admin)):
    with db.read() as conn:
        rows = conn.execute(text("SELECT user_id, email, full_name, role, is_active, created_at, last_login_at "
                                 "FROM app.users ORDER BY user_id")).mappings().all()
    return [dict(r) for r in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, admin: dict = Depends(require_admin)):
    validate_password_strength(body.password)
    try:
        with db.write() as conn:
            uid = conn.execute(text("INSERT INTO app.users (email, full_name, password_hash, role) "
                                    "VALUES (:e, :n, :h, :r) RETURNING user_id"),
                               {"e": body.email.lower(), "n": body.full_name.strip(),
                                "h": hash_password(body.password), "r": body.role}).scalar_one()
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "A user with this email already exists")
    audit(admin["user_id"], "user_created", target_user_id=uid, role=body.role)
    return {"user_id": uid}


@router.patch("/{user_id}")
def update_user(user_id: int, body: UserUpdate, admin: dict = Depends(require_admin)):
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nothing to update")
    if user_id == admin["user_id"] and (changes.get("role") == "user" or changes.get("is_active") is False):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot demote or deactivate your own account")
    sets, params = [], {"u": user_id}
    if "password" in changes:
        validate_password_strength(changes["password"])
        sets.append("password_hash = :h")
        params["h"] = hash_password(changes.pop("password"))
    for col in ("full_name", "role", "is_active"):
        if col in changes:
            sets.append(f"{col} = :{col}")
            params[col] = changes[col]
    with db.write() as conn:
        if changes.get("role") == "user" or changes.get("is_active") is False:
            admins = conn.execute(text("SELECT COUNT(*) FROM app.users WHERE role='admin' AND is_active "
                                       "AND user_id <> :u"), {"u": user_id}).scalar_one()
            if admins == 0:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "At least one active admin is required")
        n = conn.execute(text(f"UPDATE app.users SET {', '.join(sets)} WHERE user_id = :u"), params).rowcount
    if n == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    audit(admin["user_id"], "user_updated", target_user_id=user_id,
          fields=sorted(k for k in body.model_dump(exclude_none=True)))
    return {"ok": True}


@router.get("/audit-log")
def audit_log(limit: int = 100, admin: dict = Depends(require_admin)):
    with db.read() as conn:
        rows = conn.execute(text("SELECT a.audit_id, a.at, u.email, a.action, a.detail FROM app.audit_log a "
                                 "LEFT JOIN app.users u USING (user_id) ORDER BY a.at DESC LIMIT :n"),
                            {"n": min(limit, 500)}).mappings().all()
    return [dict(r) for r in rows]
