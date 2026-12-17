"""Application configuration, driven by environment variables.

``Config`` is imported by the app factory and also by tests/CLI entry points, so
values are read from ``os.environ`` at import time. Secret and admin values are
validated at startup by ``create_app``; the defaults here exist only to let the
development/test tooling boot without a ``.env`` file.
"""

import os
from datetime import timedelta
from pathlib import Path

# Repository root, used to anchor the default SQLite file path regardless of
# the process working directory (CLI commands and Gunicorn can differ).
BASE_DIR = Path(__file__).resolve().parent.parent


def _as_bool(value: str | None, default: bool = False) -> bool:
    """Parse the common true-ish env spelling; unset values use ``default``."""
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _as_positive_int(name: str, default: int) -> int:
    """Parse a positive integer env var, failing with a clear message."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
        if value <= 0:
            raise ValueError
    except ValueError:
        raise RuntimeError(
            f"{name} must be a positive whole number (got {raw!r})."
        ) from None
    return value


class Config:
    """Flask configuration defaults; override via env vars or a config object.

    Tests import ``TestConfig`` and pass it to ``create_app`` so they can swap
    the database URI and relax production-only secret checks.
    """

    # A stable secret is required for sessions. Generate with:
    #   python -c "import secrets; print(secrets.token_urlsafe(48))"
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-insecure-change-me")

    # DATABASE_URL is the deployment-facing name; SQLAlchemy still expects
    # SQLALCHEMY_DATABASE_URI internally. Default to a repo-local SQLite file.
    DATABASE_URI = os.environ.get(
        "DATABASE_URL"
    ) or f"sqlite:///{BASE_DIR / 'data' / 'app.db'}"
    SQLALCHEMY_DATABASE_URI = DATABASE_URI
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # Detect connections dropped by a proxy/database restart before using them.
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    if DATABASE_URI.startswith("sqlite"):
        # SQLite needs a relaxed thread check under gunicorn's thread pool.
        SQLALCHEMY_ENGINE_OPTIONS["connect_args"] = {
            "check_same_thread": False,
            "timeout": 30,
        }

    # Session/remember cookies share the security policy. ``Secure`` is opt-in
    # (typically behind HTTPS in production) because local HTTP development
    # must still receive the cookie. ``SameSite=Lax`` allows normal top-level
    # navigations while blocking cross-site POSTs; CSRF tokens remain the
    # primary protection for state changes.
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
    MAX_CONTENT_LENGTH = _as_positive_int("MAX_CONTENT_LENGTH", 1_000_000)
    # Empty means Host header checking is disabled; deployments should list
    # their public hostname(s) to prevent host-header cache/redirect attacks.
    TRUSTED_HOSTS = [
        host.strip()
        for host in os.environ.get("TRUSTED_HOSTS", "").split(",")
        if host.strip()
    ] or None

    # Long sessions/forms can sit open during a challenge attempt; expire CSRF
    # tokens after 12 hours to bound replay windows.
    WTF_CSRF_TIME_LIMIT = 12 * 60 * 60

    # First-run admin. Only used when the users table is empty.
    ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@example.com")
    ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "changeme")
    ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")

    # App identity.
    APP_NAME = "Power Darts Challenge"
    APP_SHORT_NAME = "Power Darts"

    # Shared by the paginated History view and exposed on the app config so
    # tests can exercise pagination without creating hundreds of rows.
    MAX_SESSIONS_PER_PAGE = 100
