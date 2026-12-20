"""Application settings, read from environment variables (or a local .env file)."""
import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _list(name: str, default: str) -> list[str]:
    return [v.strip() for v in os.getenv(name, default).split(",") if v.strip()]


@dataclass(frozen=True)
class Settings:
    # Writer = primary database. Reader = read replica (falls back to the writer if unavailable).
    database_url: str = os.getenv("DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/copperleaf")
    database_read_url: str = os.getenv("DATABASE_READ_URL", "")
    db_pool_size: int = int(os.getenv("DB_POOL_SIZE", "5"))
    db_connect_timeout_s: int = int(os.getenv("DB_CONNECT_TIMEOUT_S", "3"))
    reader_retry_after_s: int = int(os.getenv("READER_RETRY_AFTER_S", "30"))

    jwt_secret: str = os.getenv("JWT_SECRET", "")
    jwt_expire_minutes: int = int(os.getenv("JWT_EXPIRE_MINUTES", "480"))
    max_failed_logins: int = int(os.getenv("MAX_FAILED_LOGINS", "5"))
    lockout_minutes: int = int(os.getenv("LOCKOUT_MINUTES", "15"))
    min_password_length: int = int(os.getenv("MIN_PASSWORD_LENGTH", "10"))

    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "")
    anthropic_model: str = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")

    cors_origins: list[str] = field(default_factory=lambda: _list("CORS_ORIGINS", "http://localhost:8088"))
    environment: str = os.getenv("ENVIRONMENT", "local")

    # Bootstrap admin: created only if the users table is empty. Remove from env after first start.
    bootstrap_admin_email: str = os.getenv("ADMIN_EMAIL", "")
    bootstrap_admin_password: str = os.getenv("ADMIN_PASSWORD", "")


    def problems(self) -> list[str]:
        """Settings that would make the app fail later. Checked once at startup."""
        out = []
        if len(self.jwt_secret) < 32:
            out.append("JWT_SECRET is missing or shorter than 32 characters. Run tools/setup_env.py or set it in .env.")
        if not self.database_url.startswith(("postgresql://", "postgresql+psycopg://")):
            out.append("DATABASE_URL must start with postgresql:// or postgresql+psycopg://")
        if self.database_read_url and not self.database_read_url.startswith(("postgresql://", "postgresql+psycopg://")):
            out.append("DATABASE_READ_URL must start with postgresql:// or postgresql+psycopg:// (or be empty)")
        if self.bootstrap_admin_email and self.bootstrap_admin_password and \
                len(self.bootstrap_admin_password) < self.min_password_length:
            out.append(f"ADMIN_PASSWORD must be at least {self.min_password_length} characters.")
        return out


settings = Settings()
