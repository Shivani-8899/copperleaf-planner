"""
Set a new password for a user (also unlocks the account and reactivates it). For a forgotten admin password.

    docker compose exec backend-1 python -m scripts.set_password admin@example.com
    (without Docker, from backend/:  python -m scripts.set_password admin@example.com)

Asks for the new password twice (not shown on screen). Pass --make-admin to also give the admin role.
"""
import argparse
import getpass
import sys

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.database import db
from app.security import hash_password, validate_password_strength


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("email")
    ap.add_argument("--make-admin", action="store_true")
    args = ap.parse_args()
    pw = getpass.getpass("New password: ")
    if pw != getpass.getpass("Repeat new password: "):
        sys.exit("ERROR: The passwords do not match. Nothing changed.")
    try:
        validate_password_strength(pw)
    except HTTPException as exc:
        sys.exit(f"ERROR: {exc.detail}. Nothing changed.")
    try:
        with db.write() as conn:
            n = conn.execute(text(
                "UPDATE app.users SET password_hash=:h, failed_attempts=0, locked_until=NULL, is_active=TRUE"
                + (", role='admin'" if args.make_admin else "") + " WHERE email=:e"),
                {"h": hash_password(pw), "e": args.email.lower()}).rowcount
    except OperationalError:
        sys.exit("ERROR: Cannot reach the database. Is it running? (docker compose ps)")
    if n == 0:
        sys.exit(f"ERROR: No user with email {args.email}.")
    print(f"Password updated for {args.email}" + (" (now an admin)" if args.make_admin else "") + ".")


if __name__ == "__main__":
    main()
