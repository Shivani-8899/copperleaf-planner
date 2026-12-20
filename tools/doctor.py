"""
Check this computer is ready to run Copperleaf locally, and explain common problems.

    python tools/doctor.py          (Windows: py tools\\doctor.py)

Uses only the Python standard library.
"""
import json
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_KEYS = ["POSTGRES_PASSWORD", "REPLICATION_PASSWORD", "JWT_SECRET", "ADMIN_EMAIL", "ADMIN_PASSWORD"]
ok_count = 0
problems = []


def ok(msg: str) -> None:
    global ok_count
    ok_count += 1
    print(f"  OK    {msg}")


def bad(msg: str, fix: str) -> None:
    problems.append(msg)
    print(f"  FIX   {msg}\n        -> {fix}")


def read_env() -> dict:
    env = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def fetch(url: str) -> tuple[int, str, dict]:
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return r.status, r.read(4000).decode("utf-8", "replace"), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(4000).decode("utf-8", "replace"), dict(e.headers)
    except Exception:  # noqa: BLE001 - nothing answering
        return 0, "", {}


def main() -> None:
    print("Copperleaf local setup check\n")

    # 1. Docker
    if shutil.which("docker") is None:
        bad("Docker is not installed", "Install Docker Desktop: https://www.docker.com/products/docker-desktop/")
    else:
        r = subprocess.run(["docker", "info"], capture_output=True, text=True)
        if r.returncode != 0:
            bad("Docker is installed but not running", "Start Docker Desktop and wait until it says it is running")
        else:
            ok("Docker is running")
        r = subprocess.run(["docker", "compose", "version"], capture_output=True, text=True)
        if r.returncode != 0:
            bad("'docker compose' is not available", "Update Docker Desktop (Compose v2 is included)")
        else:
            ok(r.stdout.strip().splitlines()[0] if r.stdout else "docker compose available")

    # 2. .env
    env = read_env()
    if not env:
        bad(".env file is missing", "Run: python tools/setup_env.py")
    else:
        missing = [k for k in REQUIRED_KEYS if not env.get(k)]
        if missing:
            bad(f".env is missing values for: {', '.join(missing)}", "Run: python tools/setup_env.py (or edit .env)")
        elif len(env.get("JWT_SECRET", "")) < 32:
            bad("JWT_SECRET in .env is shorter than 32 characters", "Run: python tools/setup_env.py")
        else:
            ok(".env has all required settings")

    # 3. Port and what is answering on it
    port = int(env.get("WEB_PORT", "8088") or 8088)
    url = f"http://localhost:{port}"
    if not port_in_use(port):
        ok(f"Port {port} is free (start the app with: docker compose up --build)")
    else:
        status, body, headers = fetch(f"{url}/health/ready")
        if status in (200, 503) and body.strip().startswith("{"):
            data = json.loads(body) if body.strip().startswith("{") else {}
            state = data.get("status") or (data.get("error") or {}).get("code", "unknown")
            ok(f"Copperleaf is running at {url} (health: {state})")
        else:
            _, page, _ = fetch(url)
            if "Whitelabel Error Page" in page:
                bad(f"Port {port} is used by a different program (a Java/Spring Boot app showed a "
                    "'Whitelabel Error Page')",
                    "Stop that program, or set WEB_PORT to another port in .env (e.g. 8090), then "
                    "docker compose up -d. Find it with: Windows: netstat -ano | findstr :" + str(port) +
                    "   Mac/Linux: lsof -i :" + str(port))
            else:
                bad(f"Port {port} is used by another program, not Copperleaf",
                    f"Set WEB_PORT to a free port in .env, or stop the other program "
                    f"(Windows: netstat -ano | findstr :{port}   Mac/Linux: lsof -i :{port})")

    # 4. Containers (if Docker works)
    if shutil.which("docker"):
        r = subprocess.run(["docker", "compose", "ps", "--format", "json"], cwd=ROOT, capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            rows = [json.loads(line) for line in r.stdout.strip().splitlines() if line.startswith("{")]
            if not rows and r.stdout.strip().startswith("["):
                rows = json.loads(r.stdout)
            for c in rows:
                name, state, health = c.get("Service"), c.get("State"), c.get("Health", "")
                if name == "loader":
                    code = c.get("ExitCode", 0)
                    (ok if code == 0 else lambda m: bad(m, "See: docker compose logs loader"))(
                        f"loader finished (exit code {code})")
                elif state == "running" and health in ("", "healthy"):
                    ok(f"{name} is running {('(' + health + ')') if health else ''}")
                else:
                    bad(f"{name} is {state} {health}".strip(), f"See: docker compose logs {name}")

    print()
    if problems:
        print(f"{len(problems)} thing(s) to fix. See the Troubleshooting section of README.md.")
        sys.exit(1)
    print("Everything looks good.")


if __name__ == "__main__":
    main()
