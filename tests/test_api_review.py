"""Regression tests for API validation, PBs, variants, and edit metadata."""

from __future__ import annotations

from datetime import date

import pytest

from app.extensions import db
from app.games import GAME_BY_SLUG
from app.models import DartSet, PlaySession, User


@pytest.mark.parametrize("field", ["mode", "game_slug", "variant"])
@pytest.mark.parametrize("bad_value", [1, ["bonus"], {"value": "bonus"}, True])
def test_api_rejects_non_string_fields(admin_client, field, bad_value):
    payload = {
        "mode": "bonus",
        "game_slug": "cricket-count-up",
        "variant": "",
        "visits": [[1, 1, 1]] * 7,
    }
    payload[field] = bad_value
    response = admin_client.post("/api/sessions", json=payload)
    assert response.status_code == 400
    assert response.get_json()["ok"] is False


@pytest.mark.parametrize("bad_week", [1.5, True, "1.5"])
def test_api_rejects_non_integral_weeks(admin_client, bad_week):
    response = admin_client.post(
        "/api/sessions", json={"week": bad_week, "visits": [3] * 20}
    )
    assert response.status_code == 400


@pytest.mark.parametrize("bad_id", [1, 1.5, "1", True])
def test_api_rejects_any_edit_payload(admin_client, bad_id):
    response = admin_client.post(
        "/api/sessions",
        json={"session_id": bad_id, "visits": [3] * 20},
    )
    assert response.status_code == 400
    assert "cannot be edited" in response.get_json()["error"]


def test_setup_metadata_is_bounded(admin_client):
    response = admin_client.post(
        "/api/sessions",
        json={
            "week": 1,
            "visits": [3] * 20,
            "setup": {"blob": "x" * 5000},
        },
    )
    assert response.status_code == 400
    assert "setup" in response.get_json()["error"]


def test_edit_payload_leaves_stored_attempt_unchanged(app, admin_client):
    created = admin_client.post(
        "/api/sessions", json={"week": 1, "visits": [3] * 20}
    )
    session_id = created.get_json()["session"]["id"]
    assert created.get_json()["session"]["points"] == 300

    blocked = admin_client.post(
        "/api/sessions", json={"session_id": session_id, "visits": [0] * 20}
    )
    assert blocked.status_code == 400
    assert blocked.get_json()["error"].startswith("Saved attempts cannot be edited")
    with app.app_context():
        attempts = PlaySession.query.all()
        assert len(attempts) == 1
        assert attempts[0].points == 300
        assert attempts[0].secondary == 60


def test_equal_points_with_more_secondary_is_pb(admin_client):
    visits = [[2, 0, 0]] + [[0, 0, 0]] * 6
    first = admin_client.post(
        "/api/sessions",
        json={"mode": "bonus", "game_slug": "cricket-count-up", "visits": visits},
    )
    assert first.get_json()["session"]["secondary"] == 1

    tied_with_more_hits = [[1, 1, 0]] + [[0, 0, 0]] * 6
    second = admin_client.post(
        "/api/sessions",
        json={
            "mode": "bonus",
            "game_slug": "cricket-count-up",
            "visits": tied_with_more_hits,
        },
    )
    assert second.get_json()["session"]["points"] == 2
    assert second.get_json()["session"]["secondary"] == 2
    assert second.get_json()["pb"]["is_pb"] is True
    assert second.get_json()["pb"]["previous_secondary"] == 1


def test_legacy_casual_score_does_not_suppress_challenge_pb(app, admin_client):
    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        db.session.add(
            PlaySession(
                user_id=user.id,
                game_slug="double-trouble",
                mode="casual",
                played_at=date.today(),
                points=300,
                secondary=60,
                visits=[3] * 20,
            )
        )
        db.session.commit()

    response = admin_client.post(
        "/api/sessions", json={"week": 1, "visits": [2] * 20}
    )
    assert response.get_json()["session"]["points"] == 200
    assert response.get_json()["pb"]["is_pb"] is True


def test_non_variant_game_rejects_meaningless_variant(admin_client):
    response = admin_client.post(
        "/api/sessions",
        json={
            "mode": "bonus",
            "game_slug": "cricket-count-up",
            "variant": "anything",
            "visits": [[1, 1, 1]] * 7,
        },
    )
    assert response.status_code == 400


def test_invalid_variant_route_falls_back_to_default(admin_client):
    page = admin_client.get("/play/game/bobs-27?variant=bogus")
    assert page.status_code == 200
    assert b'data-variant="classic"' in page.data


def test_bullseye_accepts_more_than_former_200_round_cap(admin_client):
    visits = [[25, 0, 0]] * 200 + [[0, 0, 0]]
    response = admin_client.post(
        "/api/sessions",
        json={"mode": "bonus", "game_slug": "bullseye-count-up", "visits": visits},
    )
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["session"]["points"] == 5000
    with admin_client.application.app_context():
        attempt = PlaySession.query.one()
        assert len(attempt.visits) == 201
        game = GAME_BY_SLUG["bullseye-count-up"]
        assert game.darts_for_visits(attempt.visits) == 603


def test_new_attempt_can_be_saved_with_no_dart_set(app, admin_client):
    admin_client.post("/account/darts", data={"name": "Target 22g", "weight_grams": "22"})
    admin_client.post("/account/darts/toggle", data={"enabled": "1"})

    response = admin_client.post(
        "/api/sessions",
        json={"week": 1, "visits": [3] * 20, "dart_set_id": None},
    )
    assert response.status_code == 200
    with app.app_context():
        attempt = PlaySession.query.one()
        assert attempt.dart_set_id is None
        assert attempt.dart_set_name == ""
