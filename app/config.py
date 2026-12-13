"""Application configuration, driven by environment variables."""

import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Config:
    # A stable secret is required for sessions. Generate with:
    #   python -c "import secrets; print(secrets.token_urlsafe(48))"
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-insecure-change-me")

    DATABASE_URI = os.environ.get(
        "DATABASE_URL"
    ) or f"sqlite:///{BASE_DIR / 'data' / 'app.db'}"
    SQLALCHEMY_DATABASE_URI = DATABASE_URI
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    if DATABASE_URI.startswith("sqlite"):
        # SQLite needs a relaxed thread check under gunicorn's thread pool.
        SQLALCHEMY_ENGINE_OPTIONS["connect_args"] = {
            "check_same_thread": False,
            "timeout": 30,
        }

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _as_bool(os.environ.get("SESSION_COOKIE_SECURE"), False)
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE
    REMEMBER_COOKIE_DURATION = timedelta(days=30)

    # Trust forwarded client/IP/host headers only when the backend is private
    # and exactly one trusted reverse proxy sets them.
    TRUST_PROXY_HEADERS = _as_bool(os.environ.get("TRUST_PROXY_HEADERS"), False)
    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_CONTENT_LENGTH", "1000000"))
    TRUSTED_HOSTS = [
        host.strip()
        for host in os.environ.get("TRUSTED_HOSTS", "").split(",")
        if host.strip()
    ] or None

    WTF_CSRF_TIME_LIMIT = 12 * 60 * 60

    # First-run admin. Only used when the users table is empty.
    ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@example.com")
    ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "changeme")
    ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")

    # App identity.
    APP_NAME = "Power Darts Challenge"
    APP_SHORT_NAME = "Power Darts"

    # Program.
    WEEKS = 24
    VISITS_PER_SESSION = 20

    MAX_SESSIONS_PER_PAGE = 100
