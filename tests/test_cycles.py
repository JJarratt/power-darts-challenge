"""Regression tests for cycle rollover, resets, and the daily gate."""

from __future__ import annotations

from datetime import date, timedelta

from app.cycles import (
    current_week,
    monday_of,
    next_monday,
    repair_empty_duplicate_cycles,
    reset_cycle,
    weekly_unlocked,
)
from app.extensions import db
from app.games import PROGRAM_SEQUENCE
from app.models import ChallengeCycle, PlaySession, User


def _admin_user() -> User:
    return User.query.filter_by(email="admin@test.local").one()


def test_page_rollover_is_committed(app, admin_client):
    today = date.today()
    with app.app_context():
        cycle = _admin_user().cycles[0]
        cycle.start_date = monday_of(today) - timedelta(weeks=25)
        cycle.program_started_at = cycle.start_date
        cycle.end_date = None
        cycle.program_sequence = list(PROGRAM_SEQUENCE)
        db.session.commit()

    assert admin_client.get("/").status_code == 200
    with app.app_context():
        cycles = ChallengeCycle.query.order_by(ChallengeCycle.number).all()
        assert len(cycles) == 2
        assert cycles[0].end_date is not None
        assert cycles[1].start_date <= today <= cycles[1].scheduled_end


def test_long_absence_rolls_to_cycle_covering_today(app, admin_client):
    today = date.today()
    with app.app_context():
        cycle = _admin_user().cycles[0]
        cycle.start_date = monday_of(today) - timedelta(weeks=53)
        cycle.program_started_at = cycle.start_date
        cycle.end_date = None
        cycle.program_sequence = list(PROGRAM_SEQUENCE)
        db.session.commit()

    assert admin_client.get("/").status_code == 200
    with app.app_context():
        cycles = ChallengeCycle.query.order_by(ChallengeCycle.number).all()
        assert len(cycles) == 3
        active = cycles[-1]
        assert active.number == 3
        assert active.start_date <= today <= active.scheduled_end
        assert 1 <= current_week(active, today) <= 24


def test_repeated_reset_replaces_empty_scheduled_cycle(app, admin_client):
    start = next_monday()
    with app.app_context():
        user = _admin_user()
        reset_cycle(user, start, date.today())
        db.session.commit()
        reset_cycle(user, start, date.today())
        db.session.commit()

        cycles = ChallengeCycle.query.order_by(ChallengeCycle.number).all()
        assert len(cycles) == 2
        future = [c for c in cycles if c.start_date > date.today()]
        assert len(future) == 1
        assert future[0].start_date == start


def test_duplicate_repair_removes_only_empty_exact_duplicates(app, admin_client):
    start = next_monday()
    with app.app_context():
        user = _admin_user()
        first = ChallengeCycle(
            user=user,
            number=2,
            start_date=start,
            program_sequence=list(PROGRAM_SEQUENCE),
        )
        second = ChallengeCycle(
            user=user,
            number=3,
            start_date=start,
            program_sequence=list(PROGRAM_SEQUENCE),
        )
        db.session.add_all([first, second])
        db.session.commit()

        removed, ambiguous = repair_empty_duplicate_cycles()
        assert removed == 1
        assert ambiguous == 0
        remaining = ChallengeCycle.query.filter_by(start_date=start).all()
        assert len(remaining) == 1
        assert remaining[0].number == 3


def test_saved_attempt_cannot_be_backdated_via_api(app, admin_client):
    created = admin_client.post(
        "/api/sessions", json={"week": 1, "visits": [3] * 20}
    )
    session_id = created.get_json()["session"]["id"]
    yesterday = date.today() - timedelta(days=1)
    with app.app_context():
        attempt = db.session.get(PlaySession, session_id)
        attempt.played_at = yesterday
        db.session.commit()
        assert not weekly_unlocked(_admin_user(), _admin_user().cycles[0], date.today())

    rejected = admin_client.post(
        "/api/sessions",
        json={
            "session_id": session_id,
            "visits": [3] * 20,
            "played_at": date.today().isoformat(),
        },
    )
    assert rejected.status_code == 400
    with app.app_context():
        assert db.session.get(PlaySession, session_id).played_at == yesterday
        assert not weekly_unlocked(_admin_user(), _admin_user().cycles[0], date.today())
