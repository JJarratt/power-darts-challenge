"""Power Darts Challenge -- application factory."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime
from pathlib import Path

import click
from flask import Flask, render_template
from flask_wtf.csrf import CSRFError
from sqlalchemy import event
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
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA synchronous=NORMAL")
    except sqlite3.DatabaseError:
        pass
    finally:
        cursor.close()


def create_app(config_object: type[Config] | object = Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_object)

    _ensure_sqlite_directory(app)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    from .models import User

    @login_manager.user_loader
    def load_user(user_id: str):
        if not user_id or not str(user_id).isdigit():
            return None
        return db.session.get(User, int(user_id))

    from . import admin, api, auth, routes

    app.register_blueprint(auth.bp)
    app.register_blueprint(routes.bp)
    app.register_blueprint(admin.bp)
    app.register_blueprint(api.bp)

    if app.config["SECRET_KEY"] in {"", "dev-only-insecure-change-me"}:
        app.logger.warning(
            "SECRET_KEY is not set. Sessions are signed with a public default; "
            "set SECRET_KEY before exposing this app to a network."
        )

    _register_context(app)
    _register_cli(app)
    _register_errors(app)

    with app.app_context():
        db.create_all()
        _ensure_schema()
        ensure_seed_admin(app)

    return app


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

    with db.engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))
        # Traditional was replaced by Steel; carry an existing choice over.
        connection.execute(
            text("UPDATE users SET theme = 'steel' WHERE theme = 'traditional'")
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
        db.create_all()
        click.echo("Database ready.")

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
            "manifest-src 'self'; worker-src 'self'; base-uri 'self'; form-action 'self'",
        )
        return response
