"""Shared pytest fixtures."""

from __future__ import annotations

import pytest

from app import create_app
from app.config import Config


@pytest.fixture(autouse=True)
def _reset_login_throttle(request):
    """Keep the database-backed login throttle independent between tests."""
    if "app" not in request.fixturenames:
        yield
        return
    from app.extensions import db
    from app.models import LoginAttempt

    application = request.getfixturevalue("app")
    with application.app_context():
        LoginAttempt.query.delete()
        db.session.commit()
    yield
    with application.app_context():
        LoginAttempt.query.delete()
        db.session.commit()


class TestConfig(Config):
    TESTING = True
    SECRET_KEY = "test-secret-key"
    WTF_CSRF_ENABLED = False
    ADMIN_EMAIL = "admin@test.local"
    ADMIN_PASSWORD = "admin-password"
    ADMIN_USERNAME = "admin"


@pytest.fixture
def app(tmp_path):
    class Config_(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'test.db'}"

    application = create_app(Config_)
    # Most tests exercise the normal post-onboarding state. Focused tests set
    # this flag themselves to verify temporary-password enforcement.
    with application.app_context():
        from app.extensions import db
        from app.models import User

        admin = User.query.filter_by(email="admin@test.local").one()
        admin.must_change_password = False
        db.session.commit()
    yield application


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def login(client):
    def _login(email="admin@test.local", password="admin-password"):
        return client.post(
            "/login",
            data={"email": email, "password": password},
            follow_redirects=True,
        )

    return _login


@pytest.fixture
def admin_client(client, login):
    response = login()
    assert response.status_code == 200
    return client
