"""Power Darts Challenge -- application factory.

Wires configuration, SQLite pragmas/schema seeding, extensions, blueprints,
Jinja helpers, CLI commands, error pages and security headers. Runtime business
logic lives in the dedicated modules; this file is the composition root and is
safe to import from tests via ``create_app(TestConfig)``.
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

import click
from flask import Flask, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from flask_wtf.csrf import CSRFError
from sqlalchemy import event
from werkzeug.middleware.proxy_fix import ProxyFix
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from .config import Config
from .extensions import csrf, db, login_manager
from .games import (
    BONUS_GAMES,
    GAMES,
    GAME_BY_SLUG,
    PROGRAM_MAX_POINTS,
    PROGRAM_SEQUENCE,
    TOTAL_MAX_POINTS,
    WEEKS,
)
from .themes import THEMES, resolve_theme


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_connection, _connection_record):
    """Apply required SQLite connection settings on every new connection.

    Foreign-key enforcement is a correctness requirement (user cascades, dart
    set SET NULL), so failure to enable/verify it raises immediately instead of
    silently running without FK constraints. WAL and synchronous=NORMAL are
    best-effort performance/concurrency settings: some filesystems reject WAL,
    so those pragmas are allowed to fail without breaking the connection.
    Non-SQLite backends are left untouched.
    """
    if not isinstance(dbapi_connection, sqlite3.Connection):
        return
    cursor = dbapi_connection.cursor()
    try:
        # Foreign keys are an integrity requirement and must not be skipped
        # merely because the WAL pragma is unavailable on a filesystem.
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA foreign_keys")
        row = cursor.fetchone()
        enabled = row[0] if row else None
        if enabled != 1:
            raise RuntimeError("SQLite foreign-key enforcement could not be enabled")
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass
        try:
            cursor.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.DatabaseError:
            pass
    finally:
        cursor.close()


def create_app(config_object: type[Config] | object = Config) -> Flask:
    """Create and fully configure a Flask application instance.

    ``config_object`` can be the default class, a subclass (``TestConfig``) or
    any object exposing Flask config attributes. Production-only safety checks
    for secrets/admin passwords and schema verification are skipped under
    ``TESTING``; every other environment fails fast on misconfiguration.
    """
    app = Flask(__name__)
    app.config.from_object(config_object)

    # Refuse weak/placeholder signing secrets outside tests; tests deliberately
    # use short values and create throwaway databases.
    secret = str(app.config.get("SECRET_KEY") or "")
    placeholders = {
        "dev-only-insecure-change-me",
        "change-me-to-a-long-random-string",
        "change-me",
        "changeme",
    }
    if not app.config["TESTING"] and (
        len(secret) < 32 or secret in placeholders
    ):
        raise RuntimeError(
            "SECRET_KEY must be a non-placeholder random value of at least "
            "32 characters before starting the application."
        )

    if app.config.get("TRUST_PROXY_HEADERS"):
        # Only safe when direct backend access is blocked and one trusted proxy
        # supplies these headers. ProxyFix rewrites REMOTE_ADDR/scheme/host from
        # exactly one hop of X-Forwarded-* headers (used by login throttling,
        # secure redirects and host checks). See .env.example.
        app.wsgi_app = ProxyFix(
            app.wsgi_app, x_for=1, x_proto=1, x_host=1
        )

    _ensure_sqlite_directory(app)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    from .models import User

    @login_manager.user_loader
    def load_user(session_token: str):
        # Identity is the random session_token, not the integer PK, so deleted
        # IDs cannot be resurrected. Reject oversized values before querying.
        if not session_token or len(session_token) > 64:
            return None
        return User.query.filter_by(session_token=session_token).first()

    from . import admin, api, auth, routes

    app.register_blueprint(auth.bp)
    app.register_blueprint(routes.bp)
    app.register_blueprint(admin.bp)
    app.register_blueprint(api.bp)

    _register_auth_guard(app)
    _register_context(app)
    _register_cli(app)
    _register_errors(app)

    with app.app_context():
        # Tests get a fresh schema automatically. Production assumes the
        # baseline was created by `flask migrate`; fail fast if it is missing
        # rather than serving 500s. Skip verification while the migrate CLI
        # itself is starting (tables do not exist yet).
        running_migration = "migrate" in sys.argv[1:]
        if app.config["TESTING"]:
            db.create_all()
            ensure_seed_admin(app)
        elif not running_migration:
            _verify_schema()
            ensure_seed_admin(app)

    return app


def _verify_schema() -> None:
    """Fail fast when a web worker starts without the baseline schema.

    Checks every metadata table exists and every declared column is present.
    Extra columns/tables are tolerated (allows additive manual repair), while
    missing tables/columns or renamed columns stop startup with a clear error.
    """
    from sqlalchemy import inspect

    inspector = inspect(db.engine)
    missing_tables = sorted(
        set(db.metadata.tables) - set(inspector.get_table_names())
    )
    if missing_tables:
        raise RuntimeError(
            "Database schema is missing tables "
            f"{missing_tables}; run `flask migrate` before starting the web process."
        )
    for table_name, table in db.metadata.tables.items():
        existing = {
            column["name"] for column in inspector.get_columns(table_name)
        }
        if {column.name for column in table.columns} - existing:
            raise RuntimeError(
                "Database schema is not compatible with this version; start "
                "with a fresh database (see README)."
            )


def _ensure_sqlite_directory(app: Flask) -> None:
    """Create the parent directory for a file-backed SQLite database.

    In-memory and empty URIs need no directory; other database backends are
    ignored. Resolving the path expands ``~`` and makes relative paths explicit
    before ``mkdir`` so first run works without a pre-created ``data/`` folder.
    """
    uri = app.config["SQLALCHEMY_DATABASE_URI"]
    if not uri.startswith("sqlite:///"):
        return
    path = uri.replace("sqlite:///", "", 1)
    if path in {":memory:", ""}:
        return
    Path(path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)


def ensure_seed_admin(app: Flask) -> None:
    """Create the first admin account when the database is empty.

    Only runs when there are zero users, so it never overwrites a configured
    account later. Outside tests, ADMIN_PASSWORD must be strong and not a
    placeholder, preventing accidental deployment with default credentials.
    The seeded admin is forced to change the password on first login.
    """
    from .models import User

    if User.query.count() > 0:
        return

    password = app.config["ADMIN_PASSWORD"]
    if not app.config["TESTING"] and (
        len(password) < 8
        or password in {"", "changeme", "changeme-please", "password"}
    ):
        raise RuntimeError(
            "ADMIN_PASSWORD must be explicitly set to a strong, non-placeholder "
            "value before the first run."
        )

    admin = User(
        email=app.config["ADMIN_EMAIL"].strip().lower(),
        username=app.config["ADMIN_USERNAME"].strip(),
        is_admin=True,
        must_change_password=True,
    )
    admin.set_password(app.config["ADMIN_PASSWORD"])
    db.session.add(admin)
    try:
        db.session.commit()
    except IntegrityError:
        # Multiple Gunicorn workers can boot simultaneously; the loser rolls
        # back and keeps using the admin the winner inserted.
        db.session.rollback()
        return
    app.logger.warning(
        "Seeded admin account %s -- change the password after first login.",
        admin.email,
    )


def _register_auth_guard(app: Flask) -> None:
    """Require temporary credentials to be rotated before using the app.

    Admin-created/reset accounts have ``must_change_password`` set. Until they
    change it, only the password page, logout, static/PWA/health endpoints and
    error/unknown routes are reachable; normal pages redirect to the password
    form and API calls receive JSON 403 so JS does not try to parse a redirect.
    Flask/Werkzeug itself enforces the optional ``TRUSTED_HOSTS`` config before
    routing, so no duplicate host check is needed here.
    """

    @app.before_request
    def require_password_rotation():
        if not current_user.is_authenticated or not current_user.must_change_password:
            return None
        allowed = {
            "auth.change_password",
            "auth.logout",
            "static",
            "main.healthz",
            "main.manifest",
            "main.service_worker",
            "main.favicon",
            "main.robots",
        }
        # ``endpoint is None`` lets unmatched URLs finish to the normal 404
        # error handler instead of bouncing through the password page.
        if request.endpoint in allowed or request.endpoint is None:
            return None
        if request.path.startswith("/api/"):
            return jsonify(ok=False, error="Change your temporary password first."), 403
        return redirect(url_for("auth.change_password"))


def _register_context(app: Flask) -> None:
    """Register shared template globals/filters used across all pages."""

    @app.context_processor
    def inject_globals():
        # Expose the resolved theme and immutable game/program metadata to every
        # template so base navigation/cards do not need route-specific context.
        from .models import utcnow

        if current_user.is_authenticated:
            current_theme = resolve_theme(current_user.theme)
        else:
            current_theme = resolve_theme(None)

        return {
            "now": utcnow(),
            "current_theme": current_theme,
            "themes": THEMES,
            "APP_NAME": app.config["APP_NAME"],
            "APP_SHORT_NAME": app.config["APP_SHORT_NAME"],
            "GAMES": GAMES,
            "BONUS_GAMES": BONUS_GAMES,
            "GAME_BY_SLUG": GAME_BY_SLUG,
            "PROGRAM_SEQUENCE": PROGRAM_SEQUENCE,
            "WEEKS": WEEKS,
            "TOTAL_MAX_POINTS": TOTAL_MAX_POINTS,
            "PROGRAM_MAX_POINTS": PROGRAM_MAX_POINTS,
        }

    @app.template_filter("num")
    def format_number(value):
        """Format whole numbers with thousands separators (fallback original)."""
        try:
            return f"{int(value):,}"
        except (TypeError, ValueError):
            return value

    @app.template_filter("datefmt")
    def format_date(value):
        """Render dates as ``dd Mon yyyy`` (e.g. 05 Jan 2026)."""
        if isinstance(value, (date, datetime)):
            return value.strftime("%d %b %Y")
        return value

    @app.template_filter("datefmt_mdy")
    def format_date_mdy(value):
        """Render dates as ``Mon d yyyy`` (US-friendly history exports/tables)."""
        if isinstance(value, (date, datetime)):
            return f"{value:%b} {value.day} {value:%Y}"
        return value

    @app.template_filter("secondary")
    def format_secondary(value, game):
        """Render a secondary stat with its unit, e.g. '6 doubles'.

        Uses the game's ``secondary_label`` (lowercased), naively singularising
        a trailing ``s`` for a count of one. Invalid/blank values pass through
        unchanged so legacy rows do not break rendering.
        """
        try:
            count = int(value or 0)
        except (TypeError, ValueError):
            return value
        label = (getattr(game, "secondary_label", "") or "").strip().lower()
        if count == 1 and label.endswith("s"):
            label = label[:-1]
        return f"{count} {label}".strip()


def _register_cli(app: Flask) -> None:
    """Register operational CLI commands (``flask migrate/create-admin/...``)."""

    @app.cli.command("migrate")
    def migrate():
        """Create the current baseline schema on a fresh database.

        There is no versioned migration framework: the app targets a fresh
        baseline and verifies columns at startup. This command also runs via the
        migration startup exemption in ``create_app``.
        """
        db.create_all()
        click.echo("Database migration complete.")

    @app.cli.command("create-admin")
    @click.argument("email")
    @click.argument("password")
    @click.option("--username", default=None)
    def create_admin(email: str, password: str, username: str | None):
        """Create an admin user (or reset an existing user's password).

        Existing accounts are promoted to admin and given the new password with
        ``must_change_password=False`` (CLI operator is trusted); new accounts
        default their username to the email local part truncated to 80 chars.
        """
        from .models import User

        email = email.strip().lower()
        user = User.query.filter_by(email=email).first()
        if user is None:
            user = User(
                email=email,
                username=(username or email.split("@")[0])[:80],
                is_admin=True,
            )
            db.session.add(user)
            click.echo(f"Created admin {email}.")
        else:
            user.is_admin = True
            click.echo(f"Updated {email}.")
        user.set_password(password)
        user.must_change_password = False
        db.session.commit()

    @app.cli.command("seed-admin")
    def seed_admin_command():
        """Ensure an admin exists based on ADMIN_* environment variables.

        Useful in container/setup scripts; same no-op-if-users-exist and
        production password checks as startup seeding.
        """
        ensure_seed_admin(app)
        click.echo("Admin check complete.")


def _register_errors(app: Flask) -> None:
    """Map common errors to friendly pages and add security response headers."""

    @app.errorhandler(CSRFError)
    def csrf_error(error):
        # Expired/missing CSRF tokens render the normal error template with a
        # plain explanation instead of Werkzeug's technical 400 page.
        return (
            render_template(
                "error.html",
                code=400,
                message="That form expired. Please try again.",
            ),
            400,
        )

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("error.html", code=403, message="Not allowed."), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("error.html", code=404, message="Page not found."), 404

    @app.errorhandler(500)
    def server_error(_error):
        return (
            render_template("error.html", code=500, message="Something went wrong."),
            500,
        )

    @app.after_request
    def security_headers(response):
        """Apply defence-in-depth headers to every response.

        ``setdefault`` preserves headers explicitly set by routes (for example
        no-cache on the service worker). CSP allows same-origin scripts only
        (no inline JS) plus inline styles because templates/gradients use style
        attributes; image data URIs support icons/charts. HSTS is only sent
        when cookies are Secure (HTTPS deployments). Sensitive/authenticated
        pages are marked no-store so proxies/browsers do not retain them.
        """
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; font-src 'self'; connect-src 'self'; "
            "manifest-src 'self'; worker-src 'self'; base-uri 'self'; form-action 'self'; "
            "frame-ancestors 'self'",
        )
        if app.config["SESSION_COOKIE_SECURE"]:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000"
            )
        # Private pages should not be cached; include auth/account/admin paths
        # for anonymous responses too (login/invite pages contain tokens/forms).
        sensitive = (
            current_user.is_authenticated
            or request.path.startswith(("/login", "/invite/", "/account", "/admin"))
        )
        if sensitive:
            response.headers["Cache-Control"] = "no-store"
        return response
