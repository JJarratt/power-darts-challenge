"""Self-service username changes on the Account page."""

from __future__ import annotations

import pytest

from app.extensions import db
from app.models import Invite, User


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


def test_unicode_case_variant_is_rejected(app, admin_client):
    with app.app_context():
        other = User(email="emile@test.local", username="Émile")
        other.set_password("emile-password")
        db.session.add(other)
        db.session.commit()

    response = admin_client.post(
        "/account/username", data={"username": "émile"}, follow_redirects=True
    )
    assert b"That username is taken." in response.data
    with app.app_context():
        assert _admin(app).username == "admin"


def test_admin_create_rejects_case_variant(app, admin_client):
    with app.app_context():
        owner = User(email="owner@test.local", username="CaseOwner")
        owner.set_password("owner-password")
        db.session.add(owner)
        db.session.commit()

    response = admin_client.post(
        "/admin/users",
        data={
            "email": "new@test.local",
            "username": "caseowner",
            "password": "new-password",
        },
    )
    assert b"That username is taken." in response.data
    with app.app_context():
        assert User.query.filter_by(username="caseowner").first() is None


def test_invite_signup_rejects_case_variant(app, admin_client):
    with app.app_context():
        owner = User(email="owner@test.local", username="InviteOwner")
        owner.set_password("owner-password")
        db.session.add(owner)
        db.session.commit()

    admin_client.post("/admin/invites", data={"days": "7"})
    with app.app_context():
        token = Invite.query.one().token
    admin_client.post("/logout")

    response = admin_client.post(
        f"/invite/{token}",
        data={
            "username": "inviteowner",
            "email": "new@test.local",
            "password": "new-password",
            "confirm": "new-password",
        },
    )
    assert b"That username is taken." in response.data
    with app.app_context():
        assert User.query.filter_by(username="inviteowner").first() is None
        assert Invite.query.one().used_at is None
