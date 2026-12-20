"""
Create the .env file for the local Docker stack, with strong random secrets.

    python tools/setup_env.py            (Windows: py tools\\setup_env.py)

Asks for the admin email and a port, generates everything else, and prints the admin password once.
Uses only the Python standard library.
"""
import secrets
import socket
import string
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) != 0


def ask(prompt: str, default: str) -> str:
    try:
        value = input(f"{prompt} [{default}]: ").strip()
    except EOFError:
        value = ""
    return value or default


def strong_password() -> str:
    alphabet = string.ascii_letters + string.digits
    core = "".join(secrets.choice(alphabet) for _ in range(14))
    return f"Cl-{core}-{secrets.randbelow(90) + 10}"


def main() -> None:
    if ENV.exists():
        answer = ask(f"{ENV.name} already exists. Overwrite it? (yes/no)", "no")
        if answer.lower() not in ("y", "yes"):
            print("Kept the existing .env. Nothing changed.")
            return

    port = 8088
    while not port_free(port):
        print(f"Port {port} is already used by another program on this computer.")
        port += 1
    while True:
        answer = ask("Port for the web app", str(port))
        if answer.isdigit() and 1024 <= int(answer) <= 65535:
            port = int(answer)
            break
        print("Please enter a number between 1024 and 65535.")
    if not port_free(port):
        print(f"Warning: port {port} is in use. Docker will fail to start the web app on it.")

    admin_email = ask("Admin email", "admin@example.com")
    admin_password = strong_password()
    api_key = ask("Claude API key (optional, press Enter to skip)", "")

    ENV.write_text("\n".join([
        f"WEB_PORT={port}",
        f"POSTGRES_PASSWORD={secrets.token_urlsafe(24)}",
        f"REPLICATION_PASSWORD={secrets.token_urlsafe(24)}",
        f"JWT_SECRET={secrets.token_urlsafe(48)}",
        "JWT_EXPIRE_MINUTES=480",
        f"ADMIN_EMAIL={admin_email}",
        f"ADMIN_PASSWORD={admin_password}",
        f"ANTHROPIC_API_KEY={api_key}",
        "ANTHROPIC_MODEL=claude-sonnet-5-5",
        "",
    ]), encoding="utf-8")

    print("\nCreated .env")
    print(f"  Web app:        http://localhost:{port}")
    print(f"  Admin email:    {admin_email}")
    print(f"  Admin password: {admin_password}   <- save this now; it is also in .env")
    print("\nNext: docker compose up --build")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nCancelled.")
