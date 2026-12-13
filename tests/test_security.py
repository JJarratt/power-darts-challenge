"""Regression tests for authentication and deployment security findings."""

from __future__ import annotations

import re

import pytest
from sqlalchemy import text
from werkzeug.middleware.proxy_fix import ProxyFix

from app import _ensure_schema, create_app
from app.config import Config
from app.extensions import db
from app.models import Invite, LoginAttempt, User


def test_deleted_user_session_cannot_authenticate_as_replacement(app, admin_client):
    admin_client.post(
        "/admin/users",
        data={
            "email": "old@test.local",
            "username": "old-user",
            "password": "old-password",
        },
    )
    with app.app_context():
        old_user = User.query.filter_by(username="old-user").one()
        old_id = old_user.id
        old_user.must_change_password = False
        db.session.commit()

    old_browser = app.test_client()
    old_browser.post(
        "/login", data={"email": "old@test.local", "password": "old-password"}
    )
    assert old_browser.get("/").status_code == 200

    admin_client.post(f"/admin/users/{old_id}/delete")
    admin_client.post(
        "/admin/users",
        data={
            "email": "new@test.local",
            "username": "new-admin",
            "password": "new-password",
            "is_admin": "y",
        },
    )
    with app.app_context():
        replacement = User.query.filter_by(username="new-admin").one()
        replacement.must_change_password = False
        db.session.commit()
        assert replacement.id == old_id  # SQLite reused the row ID.
        assert replacement.session_token

    response = old_browser.get("/", follow_redirects=False)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_admin_password_reset_revokes_existing_session(app, admin_client):
    with app.app_context():
        user = User(email="player@test.local", username="player")
        user.set_password("player-password")
        db.session.add(user)
        db.session.commit()
        user_id = user.id

    browser = app.test_client()
    browser.post(
        "/login", data={"email": "player@test.local", "password": "player-password"}
    )
    assert browser.get("/").status_code == 200

    admin_client.post(f"/admin/users/{user_id}/reset")
    response = browser.get("/", follow_redirects=False)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_password_change_preserves_current_browser_and_revokes_others(app, admin_client):
    with app.app_context():
        user = User(email="player@test.local", username="player")
        user.set_password("player-password")
        db.session.add(user)
        db.session.commit()

    current = app.test_client()
    other = app.test_client()
    for browser in (current, other):
        browser.post(
            "/login",
            data={"email": "player@test.local", "password": "player-password"},
        )
        assert browser.get("/").status_code == 200

    changed = current.post(
        "/account/password",
        data={
            "current_password": "player-password",
            "password": "replacement-password",
            "confirm": "replacement-password",
        },
    )
    assert changed.status_code == 302
    assert current.get("/").status_code == 200
    assert other.get("/").status_code == 302


def test_temporary_password_is_enforced_and_rotation_restores_access(app, admin_client):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").one()
        admin.must_change_password = True
        db.session.commit()

    home = admin_client.get("/", follow_redirects=False)
    assert home.status_code == 302
    assert "/account/password" in home.headers["Location"]
    assert admin_client.get("/account/password").status_code == 200
    assert admin_client.post(
        "/api/sessions", json={"week": 1, "visits": [3] * 20}
    ).status_code == 403

    changed = admin_client.post(
        "/account/password",
        data={
            "current_password": "admin-password",
            "password": "a-new-admin-password",
            "confirm": "a-new-admin-password",
        },
    )
    assert changed.status_code == 302
    assert admin_client.get("/").status_code == 200


def test_login_throttle_is_shared_between_clients(app, client):
    other_worker_client = app.test_client()
    for index in range(12):
        browser = client if index % 2 == 0 else other_worker_client
        response = browser.post(
            "/login",
            data={"email": "missing@test.local", "password": "wrong-password"},
        )
        assert response.status_code == 200

    throttled = other_worker_client.post(
        "/login",
        data={"email": "missing@test.local", "password": "wrong-password"},
    )
    assert throttled.status_code == 429
    with app.app_context():
        assert LoginAttempt.query.count() == 12


def test_placeholder_secret_fails_closed():
    class InsecureConfig(Config):
        TESTING = False
        SECRET_KEY = "change-me-to-a-long-random-string"

    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app(InsecureConfig)


def test_session_token_migration_populates_existing_users(app):
    with app.app_context():
        # Simulate the pre-review schema without rebuilding production data.
        with db.engine.begin() as connection:
            connection.execute(text("DROP INDEX IF EXISTS ix_users_session_token"))
            connection.execute(text("ALTER TABLE users DROP COLUMN session_token"))
        db.session.expire_all()
        _ensure_schema()
        rows = db.session.execute(
            text("SELECT session_token FROM users")
        ).scalars().all()
        assert rows
        assert all(rows)
        assert len(set(rows)) == len(rows)


def test_targeted_invite_ignores_submitted_email_change(app, admin_client):
    admin_client.post(
        "/admin/invites", data={"email": "intended@test.local", "days": "7"}
    )
    with app.app_context():
        token = Invite.query.one().token
    admin_client.post("/logout")

    response = admin_client.post(
        f"/invite/{token}",
        data={
            "username": "invitee",
            "email": "other@test.local",
            "password": "invitee-password",
            "confirm": "invitee-password",
        },
    )
    assert response.status_code == 302
    with app.app_context():
        assert User.query.filter_by(username="invitee").one().email == (
            "intended@test.local"
        )


def test_proxy_support_is_opt_in(tmp_path):
    class ProxyConfig(Config):
        TESTING = True
        WTF_CSRF_ENABLED = False
        SECRET_KEY = "test-secret-key"
        ADMIN_EMAIL = "admin@test.local"
        ADMIN_PASSWORD = "admin-password"
        ADMIN_USERNAME = "admin"
        TRUST_PROXY_HEADERS = True
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'proxy.db'}"

    application = create_app(ProxyConfig)
    assert isinstance(application.wsgi_app, ProxyFix)


def test_trusted_hosts_are_enforced_when_configured(app, client):
    app.config["TRUSTED_HOSTS"] = ["example.test", ".internal.test"]
    assert client.get("/healthz", headers={"Host": "example.test"}).status_code == 200
    assert client.get("/healthz", headers={"Host": "app.internal.test"}).status_code == 200
    assert client.get("/healthz", headers={"Host": "evil.test"}).status_code == 400


def test_csrf_is_enforced_when_enabled(tmp_path):
    class CsrfConfig(Config):
        TESTING = True
        WTF_CSRF_ENABLED = True
        SECRET_KEY = "test-secret-key"
        ADMIN_EMAIL = "admin@test.local"
        ADMIN_PASSWORD = "admin-password"
        ADMIN_USERNAME = "admin"
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'csrf.db'}"

    application = create_app(CsrfConfig)
    with application.app_context():
        admin = User.query.filter_by(email="admin@test.local").one()
        admin.must_change_password = False
        db.session.commit()

    client = application.test_client()
    login_page = client.get("/login").get_data(as_text=True)
    token_match = re.search(r'name="csrf-token" content="([^"]+)"', login_page)
    assert token_match
    csrf_token = token_match.group(1)

    login = client.post(
        "/login",
        data={
            "csrf_token": csrf_token,
            "email": "admin@test.local",
            "password": "admin-password",
        },
    )
    assert login.status_code == 302

    payload = {"week": 1, "visits": [3] * 20}
    assert client.post("/api/sessions", json=payload).status_code == 400

    play_page = client.get("/play/1").get_data(as_text=True)
    meta_match = re.search(r'name="csrf-token" content="([^"]+)"', play_page)
    assert meta_match
    accepted = client.post(
        "/api/sessions", json=payload, headers={"X-CSRFToken": meta_match.group(1)}
    )
    assert accepted.status_code == 200, accepted.get_data(as_text=True)


def test_healthz_reports_database_failure(client, monkeypatch):
    from types import SimpleNamespace

    from sqlalchemy.exc import OperationalError

    class BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise OperationalError("SELECT 1", {}, Exception("db down"))

    monkeypatch.setattr(
        "app.routes.db", SimpleNamespace(session=BrokenSession())
    )
    response = client.get("/healthz")
    assert response.status_code == 503
    assert response.get_json() == {"status": "error"}


def test_max_content_length_parsing(monkeypatch):
    from app.config import _as_positive_int

    monkeypatch.delenv("MAX_CONTENT_LENGTH", raising=False)
    assert _as_positive_int("MAX_CONTENT_LENGTH", 1234) == 1234

    monkeypatch.setenv("MAX_CONTENT_LENGTH", "2048")
    assert _as_positive_int("MAX_CONTENT_LENGTH", 1234) == 2048

    for bad in ("ten", "0", "-5", "1.5"):
        monkeypatch.setenv("MAX_CONTENT_LENGTH", bad)
        with pytest.raises(RuntimeError, match="MAX_CONTENT_LENGTH"):
            _as_positive_int("MAX_CONTENT_LENGTH", 1234)


def test_web_startup_verifies_schema_without_migrating(tmp_path, monkeypatch):
    database = tmp_path / "unmigrated.db"
    class UnmigratedConfig(Config):
        TESTING = False
        WTF_CSRF_ENABLED = False
        SECRET_KEY = "a" * 48
        ADMIN_EMAIL = "admin@test.local"
        ADMIN_PASSWORD = "admin-password"
        ADMIN_USERNAME = "admin"
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{database}"

    monkeypatch.delenv("RUN_SCHEMA_MIGRATIONS", raising=False)
    with pytest.raises(RuntimeError, match="flask migrate"):
        create_app(UnmigratedConfig)
    assert database.exists()  # SQLite creates the empty file on connect.
    # The important invariant is that web startup created no application tables.

