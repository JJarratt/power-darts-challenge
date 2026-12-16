"""Admin-only CSV archive export."""

from __future__ import annotations

import csv
import io
import json
import time
import zipfile
from datetime import timedelta

from app.extensions import db
from app.models import Invite, LoginAttempt, User, utcnow

EXPORT_FILES = {
    "manifest.txt",
    "users.csv",
    "challenge_cycles.csv",
    "dart_sets.csv",
    "play_sessions.csv",
    "invites.csv",
}


def _read_csv(archive: zipfile.ZipFile, name: str) -> tuple[list[dict], str]:
    text = archive.read(name).decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text))), text


def test_export_requires_login(client):
    response = client.post("/admin/export/database")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_export_rejects_non_admins(app, admin_client):
    with app.app_context():
        player = User(email="player@test.local", username="player")
        player.set_password("player-password")
        player.must_change_password = False
        db.session.add(player)
        db.session.commit()

    other = app.test_client()
    other.post(
        "/login",
        data={"email": "player@test.local", "password": "player-password"},
    )
    response = other.post("/admin/export/database")
    assert response.status_code == 403


def test_export_is_post_only(admin_client):
    assert admin_client.get("/admin/export/database").status_code == 405


def test_admin_export_contains_safe_csv_tables(app, admin_client):
    response = admin_client.post("/api/sessions", json={"week": 1, "visits": [3] * 20})
    assert response.status_code == 200, response.get_json()
    admin_client.post(
        "/account/darts",
        data={"name": "=SUM(1,1)", "weight_grams": "22"},
    )
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").one()
        invite = Invite(
            token="secret-invite-token",
            email="invitee@test.local",
            created_by_id=admin.id,
            expires_at=utcnow() + timedelta(days=7),
        )
        db.session.add(invite)
        db.session.add(LoginAttempt(key="secret-login-key", attempted_at=time.time()))
        db.session.commit()
        password_hash = admin.password_hash
        session_token = admin.session_token

    response = admin_client.post("/admin/export/database")
    assert response.status_code == 200
    assert response.mimetype == "application/zip"
    assert "attachment" in response.headers["Content-Disposition"]
    assert "power-darts-export-" in response.headers["Content-Disposition"]
    assert response.headers["Cache-Control"] == "no-store"
    assert password_hash.encode() not in response.data
    assert session_token.encode() not in response.data
    assert b"secret-invite-token" not in response.data
    assert b"secret-login-key" not in response.data

    with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
        assert set(archive.namelist()) == EXPORT_FILES
        manifest = archive.read("manifest.txt").decode()
        assert "not a restore-ready SQLite backup" in manifest
        assert "login_attempts" not in manifest

        users, users_text = _read_csv(archive, "users.csv")
        assert "password_hash" not in users_text
        assert "session_token" not in users_text
        admin_row = next(row for row in users if row["username"] == "admin")
        assert admin_row["email"] == "admin@test.local"
        assert admin_row["is_admin"] == "true"
        assert json.loads(admin_row["outchart_routes"]) == {}

        cycles, _ = _read_csv(archive, "challenge_cycles.csv")
        assert cycles
        assert json.loads(cycles[0]["program_sequence"])

        dart_sets, _ = _read_csv(archive, "dart_sets.csv")
        assert dart_sets[0]["name"] == "'=SUM(1,1)"
        assert dart_sets[0]["weight_grams"] == "22.0"

        attempts, attempts_text = _read_csv(archive, "play_sessions.csv")
        assert len(attempts) == 1
        assert attempts[0]["game_slug"] == "double-trouble"
        assert len(json.loads(attempts[0]["visits"])) == 20
        assert attempts[0]["points"] == "300"
        header = attempts_text.splitlines()[0]
        for removed in ("metrics", "setup", "rules_version", "updated_at"):
            assert removed not in header

        invites, invites_text = _read_csv(archive, "invites.csv")
        assert "token" not in invites_text
        assert invites[0]["email"] == "invitee@test.local"


def test_admin_page_has_export_form(admin_client):
    page = admin_client.get("/admin/")
    assert b'id="database-export"' in page.data
    assert b"Export database" in page.data
    assert b'action="/admin/export/database"' in page.data
