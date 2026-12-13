"""Self-service username changes on the Account page."""

from __future__ import annotations

import pytest

from app.extensions import db
from app.models import User


def _admin(app) -> User:
    return User.query.filter_by(email="admin@test.local").one()


def test_user_can_change_own_username(app, admin_client):
    response = admin_client.post(
        "/account/username", data={"username": "newhandle"}, follow_redirects=True
    )
    assert response.status_code == 200
    assert b"Username updated." in response.data
    assert b'value="newhandle"' in response.data

    with app.app_context():
        assert _admin(app).username == "newhandle"

    # The header chip follows the rename too.
    page = admin_client.get("/")
    assert b"newhandle" in page.data


def test_non_admin_can_change_own_username(app, client):
    with app.app_context():
        player = User(email="player@test.local", username="player")
        player.set_password("player-password")
        db.session.add(player)
        db.session.commit()

    login = client.post(
        "/login", data={"email": "player@test.local", "password": "player-password"}
    )
    assert login.status_code == 302

    response = client.post(
        "/account/username", data={"username": "renamedplayer"}, follow_redirects=True
    )
    assert b"Username updated." in response.data
    with app.app_context():
        assert User.query.filter_by(email="player@test.local").one().username == (
            "renamedplayer"
        )


def test_taken_username_is_rejected_case_insensitively(app, admin_client):
    with app.app_context():
        other = User(email="other@test.local", username="SomeoneElse")
        other.set_password("other-password")
        db.session.add(other)
        db.session.commit()

    response = admin_client.post(
        "/account/username", data={"username": "someoneelse"}, follow_redirects=True
    )
    assert b"That username is taken." in response.data
    with app.app_context():
        assert _admin(app).username == "admin"


def test_own_name_case_change_is_allowed(app, admin_client):
    response = admin_client.post(
        "/account/username", data={"username": "Admin"}, follow_redirects=True
    )
    assert b"Username updated." in response.data
    with app.app_context():
        assert _admin(app).username == "Admin"


@pytest.mark.parametrize("bad_name", ["", "   ", "ab", "x" * 81])
def test_invalid_usernames_are_rejected(app, admin_client, bad_name):
    response = admin_client.post(
        "/account/username", data={"username": bad_name}, follow_redirects=True
    )
    assert b"Username must be between 3 and 80 characters." in response.data
    with app.app_context():
        assert _admin(app).username == "admin"


def test_logged_out_cannot_change_username(client):
    response = client.post("/account/username", data={"username": "newhandle"})
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]
