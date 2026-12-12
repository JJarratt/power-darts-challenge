"""Shared pytest fixtures."""

from __future__ import annotations

import pytest

from app import create_app
from app.config import Config


@pytest.fixture(autouse=True)
def _reset_login_throttle():
    """The login throttle is process-wide; keep tests independent."""
    from app import auth

    with auth._ATTEMPT_LOCK:
        auth._ATTEMPTS.clear()
    yield
    with auth._ATTEMPT_LOCK:
        auth._ATTEMPTS.clear()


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
