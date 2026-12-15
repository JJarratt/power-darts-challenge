"""Power Darts Challenge -- application factory."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

import click
from flask import Flask, current_app, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from flask_wtf.csrf import CSRFError
from sqlalchemy import event
from werkzeug.middleware.proxy_fix import ProxyFix
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from .config import Config
from .extensions import csrf, db, login_manager
from .games import (
    ALL_GAMES,
    BONUS_GAMES,
    GAMES,
    GAME_BY_SLUG,
    PROGRAM_MAX_POINTS,
    PROGRAM_SEQUENCE,
    TOTAL_MAX_POINTS,
    VISITS_PER_SESSION,
    WEEKS,
    game_for_week,
    phase_for_week,
    week_pairs,
)
from .themes import THEMES, resolve_theme


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_connection, _connection_record):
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
    app = Flask(__name__)
    app.config.from_object(config_object)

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
        # supplies these headers. See .env.example.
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
        running_migration = any(
            argument in {"migrate", "init-db"} for argument in sys.argv[1:]
        )
        if app.config["TESTING"] or os.environ.get("RUN_SCHEMA_MIGRATIONS") == "1":
            run_schema_migrations()
            ensure_seed_admin(app)
        elif running_migration:
            # The CLI command itself will run migrations; do not verify or seed
            # against a database that may not exist yet.
            pass
        elif os.environ.get("VERIFY_SCHEMA_ON_STARTUP", "1") == "1":
            _verify_schema()
            ensure_seed_admin(app)

    return app


def _verify_schema() -> None:
    """Fail fast when a web worker starts before the one-off migration."""
    from sqlalchemy import inspect

    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    required = {
        "users",
        "challenge_cycles",
        "dart_sets",
        "play_sessions",
        "invites",
        "login_attempts",
    }
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Database schema is missing tables "
            f"{sorted(missing)}; run `flask migrate` before starting the web process."
        )
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    if (
        "session_token" not in user_columns
        or "outchart_routes" not in user_columns
        or "timezone" not in user_columns
    ):
        raise RuntimeError(
            "Database schema is out of date; run `flask migrate` before "
            "starting the web process."
        )
    cycle_columns = {
        column["name"] for column in inspector.get_columns("challenge_cycles")
    }
    if not {
        "program_started_at",
        "week_dates",
        "skipped_weeks",
    }.issubset(cycle_columns):
        raise RuntimeError(
            "Database schema is out of date; run `flask migrate` before "
            "starting the web process."
        )
    session_columns = {
        column["name"] for column in inspector.get_columns("play_sessions")
    }
    if "darts_thrown" not in session_columns:
        raise RuntimeError(
            "Database schema is out of date; run `flask migrate` before "
            "starting the web process."
        )


def run_schema_migrations() -> None:
    """Create tables and apply additive upgrades in one explicit step."""
    db.create_all()
    _ensure_schema()


def _ensure_schema() -> None:
    """Additive SQLite upgrades for databases created before a feature.

    ``db.create_all()`` creates new tables but never alters existing ones.
    These ALTERs are idempotent and only add nullable/defaulted columns, so
    they are safe to run on every boot.
    """
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    statements: list[str] = []

    user_columns = {column["name"] for column in inspector.get_columns("users")}
    if "session_token" not in user_columns:
        # Existing rows receive individual random values below before the
        # unique index is created. Numeric Flask-Login cookies are deliberately
        # not accepted after this migration, so old sessions are logged out.
        statements.append(
            "ALTER TABLE users ADD COLUMN session_token "
            "VARCHAR(64) NOT NULL DEFAULT ''"
        )
    if "dart_sets_enabled" not in user_columns:
        statements.append(
            "ALTER TABLE users ADD COLUMN dart_sets_enabled "
            "BOOLEAN NOT NULL DEFAULT 0"
        )
    if "theme" not in user_columns:
        statements.append(
            "ALTER TABLE users ADD COLUMN theme "
            "VARCHAR(20) NOT NULL DEFAULT 'dracula'"
        )
    if "outchart_routes" not in user_columns:
        statements.append(
            "ALTER TABLE users ADD COLUMN outchart_routes "
            "JSON NOT NULL DEFAULT '{}'"
        )
    if "timezone" not in user_columns:
        statements.append(
            "ALTER TABLE users ADD COLUMN timezone "
            "VARCHAR(64) NOT NULL DEFAULT 'UTC'"
        )

    session_columns = {
        column["name"] for column in inspector.get_columns("play_sessions")
    }
    if "dart_set_id" not in session_columns:
        statements.append(
            "ALTER TABLE play_sessions ADD COLUMN dart_set_id INTEGER "
            "REFERENCES dart_sets(id) ON DELETE SET NULL"
        )
    if "dart_set_name" not in session_columns:
        statements.append(
            "ALTER TABLE play_sessions ADD COLUMN dart_set_name "
            "VARCHAR(80) NOT NULL DEFAULT ''"
        )
    if "darts_thrown" not in session_columns:
        statements.append(
            "ALTER TABLE play_sessions ADD COLUMN darts_thrown INTEGER"
        )

    cycle_columns = {
        column["name"] for column in inspector.get_columns("challenge_cycles")
    }
    if "program_started_at" not in cycle_columns:
        statements.append(
            "ALTER TABLE challenge_cycles ADD COLUMN program_started_at DATE"
        )
    if "week_dates" not in cycle_columns:
        statements.append(
            "ALTER TABLE challenge_cycles ADD COLUMN week_dates JSON"
        )
    if "skipped_weeks" not in cycle_columns:
        statements.append(
            "ALTER TABLE challenge_cycles ADD COLUMN skipped_weeks "
            "JSON NOT NULL DEFAULT '[]'"
        )

    with db.engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))
        # Traditional was replaced by Steel; carry an existing choice over.
        connection.execute(
            text("UPDATE users SET theme = 'steel' WHERE theme = 'traditional'")
        )

        from .models import new_session_token

        missing_tokens = connection.execute(
            text("SELECT id FROM users WHERE session_token IS NULL OR session_token = ''")
        ).fetchall()
        for row in missing_tokens:
            connection.execute(
                text("UPDATE users SET session_token = :token WHERE id = :id"),
                {"token": new_session_token(), "id": row.id},
            )
        connection.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_session_token "
                "ON users (session_token)"
            )
        )

        # Backfill darts thrown once, in chunks, so the stats rewrite can read a
        # plain integer column instead of decoding every attempt's visits JSON.
        from .games import GAME_BY_SLUG

        last_id = 0
        while True:
            rows = connection.execute(
                text(
                    "SELECT id, game_slug, visits FROM play_sessions "
                    "WHERE darts_thrown IS NULL AND id > :last ORDER BY id "
                    "LIMIT 500"
                ),
                {"last": last_id},
            ).fetchall()
            if not rows:
                break
            for row in rows:
                last_id = row.id
                game = GAME_BY_SLUG.get(row.game_slug)
                if game is None:
                    continue
                visits = row.visits
                if isinstance(visits, str):
                    try:
                        visits = json.loads(visits)
                    except ValueError:
                        continue
                connection.execute(
                    text(
                        "UPDATE play_sessions SET darts_thrown = :darts "
                        "WHERE id = :id"
                    ),
                    {"darts": game.darts_for_visits(visits), "id": row.id},
                )

        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_play_sessions_user_mode_played "
                "ON play_sessions (user_id, mode, played_at)"
            )
        )
        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_play_sessions_user_game_variant "
                "ON play_sessions (user_id, game_slug, variant)"
            )
        )

        # Existing cycles that already have challenge attempts have started;
        # backfill the frozen start marker so week 1 never slides for them.
        connection.execute(
            text(
                "UPDATE challenge_cycles SET program_started_at = ("
                "SELECT MIN(play_sessions.played_at) FROM play_sessions "
                "WHERE play_sessions.cycle_id = challenge_cycles.id "
                "AND play_sessions.mode = 'challenge'"
                ") WHERE program_started_at IS NULL AND EXISTS ("
                "SELECT 1 FROM play_sessions "
                "WHERE play_sessions.cycle_id = challenge_cycles.id "
                "AND play_sessions.mode = 'challenge'"
                ")"
            )
        )

    from .cycles import repair_empty_duplicate_cycles

    removed, ambiguous = repair_empty_duplicate_cycles()
    if removed:
        current_app.logger.warning(
            "Removed %d empty duplicate challenge cycles during schema repair.",
            removed,
        )
    if ambiguous:
        current_app.logger.warning(
            "%d duplicate cycle groups contain attempts in multiple cycles and "
            "were left unchanged for manual review.",
            ambiguous,
        )


def _ensure_sqlite_directory(app: Flask) -> None:
    uri = app.config["SQLALCHEMY_DATABASE_URI"]
    if not uri.startswith("sqlite:///"):
        return
    path = uri.replace("sqlite:///", "", 1)
    if path in {":memory:", ""}:
        return
    Path(path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)


def ensure_seed_admin(app: Flask) -> None:
    """Create the first admin account when the database is empty."""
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
        # Another worker won the first-run race; the account already exists.
        db.session.rollback()
        return
    app.logger.warning(
        "Seeded admin account %s -- change the password after first login.",
        admin.email,
    )
    if app.config["ADMIN_PASSWORD"] in {"", "changeme", "changeme-please"}:
        app.logger.warning(
            "ADMIN_PASSWORD is a placeholder value. Set a strong ADMIN_PASSWORD "
            "before the first run, or change the password immediately."
        )


def _register_auth_guard(app: Flask) -> None:
    """Require temporary credentials to be rotated before using the app.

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
        if request.endpoint in allowed or request.endpoint is None:
            return None
        if request.path.startswith("/api/"):
            return jsonify(ok=False, error="Change your temporary password first."), 403
        return redirect(url_for("auth.change_password"))


def _register_context(app: Flask) -> None:
    @app.context_processor
    def inject_globals():
        from flask_login import current_user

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
            "ALL_GAMES": ALL_GAMES,
            "BONUS_GAMES": BONUS_GAMES,
            "GAME_BY_SLUG": GAME_BY_SLUG,
            "PROGRAM_SEQUENCE": PROGRAM_SEQUENCE,
            "WEEKS": WEEKS,
            "VISITS_PER_SESSION": VISITS_PER_SESSION,
            "TOTAL_MAX_POINTS": TOTAL_MAX_POINTS,
            "PROGRAM_MAX_POINTS": PROGRAM_MAX_POINTS,
            "week_pairs": week_pairs,
            "game_for_week": game_for_week,
            "phase_for_week": phase_for_week,
            "current_year": date.today().year,
        }

    @app.template_filter("num")
    def format_number(value):
        try:
            return f"{int(value):,}"
        except (TypeError, ValueError):
            return value

    @app.template_filter("datefmt")
    def format_date(value):
        if isinstance(value, (date, datetime)):
            return value.strftime("%d %b %Y")
        return value

    @app.template_filter("datefmt_mdy")
    def format_date_mdy(value):
        if isinstance(value, (date, datetime)):
            return f"{value:%b} {value.day} {value:%Y}"
        return value

    @app.template_filter("pct")
    def format_pct(value):
        try:
            return f"{float(value):.0f}%"
        except (TypeError, ValueError):
            return value

    @app.template_filter("secondary")
    def format_secondary(value, game):
        """Render a secondary stat with its unit, e.g. '6 doubles'."""
        try:
            count = int(value or 0)
        except (TypeError, ValueError):
            return value
        label = (getattr(game, "secondary_label", "") or "").strip().lower()
        if count == 1 and label.endswith("s"):
            label = label[:-1]
        return f"{count} {label}".strip()


def _register_cli(app: Flask) -> None:
    @app.cli.command("init-db")
    def init_db():
        """Create database tables."""
        run_schema_migrations()
        click.echo("Database ready.")

    @app.cli.command("migrate")
    def migrate():
        """Apply the additive schema upgrade and conservative cycle repair."""
        run_schema_migrations()
        click.echo("Database migration complete.")

    @app.cli.command("create-admin")
    @click.argument("email")
    @click.argument("password")
    @click.option("--username", default=None)
    def create_admin(email: str, password: str, username: str | None):
        """Create an admin user (or reset an existing user's password)."""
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
        """Ensure an admin exists based on ADMIN_* environment variables."""
        ensure_seed_admin(app)
        click.echo("Admin check complete.")


def _register_errors(app: Flask) -> None:
    @app.errorhandler(CSRFError)
    def csrf_error(error):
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
        sensitive = (
            current_user.is_authenticated
            or request.path.startswith(("/login", "/invite/", "/account", "/admin"))
        )
        if sensitive:
            response.headers["Cache-Control"] = "no-store"
        return response
