"""Regression tests for the immediate correctness fixes from the code review."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import event

from app.auth import _safe_next
from app.cycles import ensure_cycle, monday_of, reset_cycle
from app.extensions import db
from app.games import GAME_BY_SLUG, PROGRAM_SEQUENCE, score_attempt
from app.models import ChallengeCycle, Invite, PlaySession, User
from app.stats import build_snapshot


@pytest.mark.parametrize(
    "target",
    [
        None,
        "",
        "https://evil.example/phish",
        "//evil.example/phish",
        "///evil.example/phish",
        "////evil.example/phish",
        "/\\evil.example/phish",
        "\\/evil.example/phish",
        "/%5cevil.example/phish",
        "/%5Cevil.example/phish",
        "/%2f%2fevil.example/phish",
        "/\tevil.example/phish",
        "week/1",
    ],
)
def test_safe_next_rejects_external_targets(target):
    assert _safe_next(target) is None


@pytest.mark.parametrize(
    "target",
    ["/", "/week/1", "/play/1", "/progress?scope=cycle&cycle=2"],
)
def test_safe_next_allows_internal_targets(target):
    assert _safe_next(target) == target


def test_login_open_redirect_falls_back_home(client):
    response = client.post(
        "/login?next=/%5cevil.example/phish",
        data={"email": "admin@test.local", "password": "admin-password"},
    )
    assert response.status_code == 302
    assert response.headers["Location"] == "/"


def test_reset_of_empty_cycle_clears_stale_calendar_state(app):
    today = monday_of(date.today())
    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        cycle = ensure_cycle(user, today)
        cycle.start_date = today - timedelta(weeks=2)
        cycle.program_started_at = cycle.start_date
        cycle.week_dates = [
            (cycle.start_date + timedelta(weeks=index + 3)).isoformat()
            for index in range(24)
        ]
        cycle.skipped_weeks = [2, 3]
        db.session.commit()

        reused = reset_cycle(user, today, today)
        db.session.commit()

        assert reused.id == cycle.id
        assert reused.start_date == today
        assert reused.program_started_at is None
        assert reused.week_dates is None
        assert reused.skipped_weeks == []


def test_home_does_not_load_attempt_visits(app, admin_client):
    created = admin_client.post("/api/sessions", json={"week": 1, "visits": [3] * 20})
    assert created.status_code == 200, created.get_json()

    statements: list[str] = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    with app.app_context():
        engine = db.engine
    event.listen(engine, "before_cursor_execute", capture)
    try:
        response = admin_client.get("/")
    finally:
        event.remove(engine, "before_cursor_execute", capture)

    assert response.status_code == 200
    assert statements
    assert not any("play_sessions.visits" in stmt for stmt in statements)


def test_admin_create_rejects_username_short_after_strip(app, admin_client):
    response = admin_client.post(
        "/admin/users",
        data={
            "email": "short@test.local",
            "username": " a ",
            "password": "new-password",
        },
    )
    assert b"between 3 and 80 characters" in response.data
    with app.app_context():
        assert User.query.filter_by(email="short@test.local").first() is None


def test_invite_rejects_username_short_after_strip(app, admin_client):
    admin_client.post("/admin/invites", data={"days": "7"})
    with app.app_context():
        token = Invite.query.one().token
    admin_client.post("/logout")

    response = admin_client.post(
        f"/invite/{token}",
        data={
            "username": " a ",
            "email": "short@test.local",
            "password": "new-password",
            "confirm": "new-password",
        },
    )
    assert b"between 3 and 80 characters" in response.data
    with app.app_context():
        assert User.query.filter_by(username="a").first() is None
        assert Invite.query.one().used_at is None


def test_bobs27_final_round_bust_keeps_bust_reason():
    game = GAME_BY_SLUG["bobs-27"]
    # One hit on each odd double, none on each even double, then a missed
    # bull: the score stays positive through D20 and busts only at the bull.
    visits = [1, 0] * 10 + [0]
    result = score_attempt(game, visits, variant="classic")
    assert result.complete is True
    assert result.ended_reason == "bust"
    assert result.points == -43


def test_cycle_comparison_best_ever_uses_secondary_tiebreak(app):
    today = date.today()
    with app.app_context():
        user = User(email="tie@test.local", username="tie")
        user.set_password("tie-password")
        cycles = [
            ChallengeCycle(
                user=user,
                number=1,
                start_date=monday_of(today) - timedelta(weeks=30),
                end_date=monday_of(today) - timedelta(weeks=7),
                program_sequence=list(PROGRAM_SEQUENCE),
            ),
            ChallengeCycle(
                user=user,
                number=2,
                start_date=monday_of(today) - timedelta(weeks=1),
                program_sequence=list(PROGRAM_SEQUENCE),
            ),
        ]
        db.session.add_all([user, *cycles])
        db.session.flush()
        for cycle, secondary in ((cycles[0], 40), (cycles[1], 50)):
            db.session.add(
                PlaySession(
                    user_id=user.id,
                    cycle_id=cycle.id,
                    week_index=2,
                    game_slug="sweet-16",
                    mode="challenge",
                    played_at=today,
                    points=200,
                    secondary=secondary,
                    visits=[2] * 20,
                    darts_thrown=60,
                )
            )
        db.session.commit()

        snapshot = build_snapshot(user, today=today)
        sweet = next(
            row for row in snapshot["cycle_comparison"] if row["game"].slug == "sweet-16"
        )
        assert sweet["best"].points == 200
        assert sweet["best"].secondary == 50
