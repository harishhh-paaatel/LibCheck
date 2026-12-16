"""All configuration and ALL business-rule numbers live in this one file.

Secrets and deployment values come from environment variables (prefix LIBCHECK_),
or from a local .env file that is never committed. See .env.example.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Used only so that development works with zero setup. Production refuses it.
DEFAULT_JWT_SECRET = "dev-only-secret-change-me"
MIN_PRODUCTION_SECRET_LENGTH = 32

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128  # stops someone sending a 10 MB "password" to burn CPU in Argon2

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LIBCHECK_",
        env_file=PROJECT_ROOT / ".env",
        extra="ignore",
        frozen=True,
    )

    # ---- deployment -------------------------------------------------------
    env: Literal["development", "test", "production"] = "development"
    database_url: str = "sqlite:///./libcheck.db"
    jwt_secret: str = DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    # Only this origin (the frontend) may call the API from a browser.
    cors_origins: list[str] = ["http://localhost:8080"]
    api_prefix: str = "/api/v1"

    # ---- database ---------------------------------------------------------
    # How long a writer waits for the SQLite write lock before giving up.
    sqlite_busy_timeout_ms: int = 5000

    # ---- business rules (money is always integer paise: 100 paise = Rs 1) --
    max_active_loans: int = 5
    loan_days: int = 14
    max_renewals: int = 2
    fine_per_day_paise: int = 500  # Rs 5 per day late
    fine_cap_paise: int = 50_000  # Rs 500 per loan
    borrow_block_over_paise: int = 10_000  # owing MORE than Rs 100 blocks borrowing
    hold_hours: int = 24  # a reserved copy is kept this long for the member to collect it
    reminder_days_before_due: int = 2

    # ---- search -----------------------------------------------------------
    fuzzy_min_score: float = 0.75  # 0..1; how similar a word must be to count as a typo match
    fuzzy_max_results: int = 50
    search_max_candidates: int = 1000  # ranked ids taken from FTS before filters

    # ---- security ---------------------------------------------------------
    access_token_minutes: int = 30
    max_failed_logins: int = 5
    lockout_minutes: int = 15

    # ---- api --------------------------------------------------------------
    default_page_size: int = 20
    max_page_size: int = 100

    # ---- email ------------------------------------------------------------
    email_max_retries: int = 3  # a failed email is tried again up to 3 more times
    # "file" = write .eml files to email_dir (local development, nothing is sent anywhere)
    # "smtp" = send to smtp_host:smtp_port (Docker Compose points this at Mailpit)
    email_backend: Literal["file", "smtp"] = "file"
    email_dir: str = "./sent_emails"
    smtp_host: str = "localhost"
    smtp_port: int = 1025  # Mailpit's default SMTP port
    email_from: str = "library@libcheck.local"
    worker_interval_seconds: int = 60

    @model_validator(mode="after")
    def refuse_weak_secret_in_production(self) -> "Settings":
        if self.env == "production":
            if self.jwt_secret == DEFAULT_JWT_SECRET:
                raise ValueError("LIBCHECK_JWT_SECRET must be set in production")
            if len(self.jwt_secret) < MIN_PRODUCTION_SECRET_LENGTH:
                raise ValueError(
                    "LIBCHECK_JWT_SECRET must be at least "
                    f"{MIN_PRODUCTION_SECRET_LENGTH} characters"
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
