"""Audit trail for security-relevant and data-changing actions."""
import json

from sqlalchemy import text

from .database import db


def audit(user_id: int | None, action: str, **detail) -> None:
    with db.write() as conn:
        conn.execute(text("INSERT INTO app.audit_log (user_id, action, detail) VALUES (:u, :a, CAST(:d AS jsonb))"),
                     {"u": user_id, "a": action, "d": json.dumps(detail, default=str)})
