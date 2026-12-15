"""Week-1 start grace and week-date overrides."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import inspect, text

from app import _ensure_schema, _verify_schema
from app.cycles import ensure_cycle, monday_of
from app.extensions import db
from app.models import ChallengeCycle, PlaySession, User, user_today


def _admin_user() -> User:
    return User.query.filter_by(email="admin@test.local").one()


def test_empty_week_one_slides_start_to_current_monday(app):
    today = date.today()
    with app.app_context():
        user = _admin_user()
        cycle = ensure_cycle(user, today)
        cycle.start_date = monday_of(today) - timedelta(weeks=2)
        cycle.program_started_at = None
        db.session.commit()

        moved = ensure_cycle(user, today)
        assert moved.id == cycle.id
        assert moved.start_date == monday_of(today)
        assert moved.program_started_at is None

        # A second empty week slides the start again.
        next_week = today + timedelta(weeks=1)
        moved = ensure_cycle(user, next_week)
        assert moved.start_date == monday_of(next_week)


def test_start_is_frozen_once_the_program_started(app):
    today = date.today()
    with app.app_context():
        user = _admin_user()
        cycle = ensure_cycle(user, today)
        cycle.start_date = monday_of(today) - timedelta(weeks=2)
        cycle.program_started_at = cycle.start_date
        db.session.commit()
        original = cycle.start_date

        moved = ensure_cycle(user, today)
        assert moved.start_date == original


def test_first_challenge_save_marks_program_started(app, admin_client):
    with app.app_context():
        today = user_today(_admin_user())
    bonus = admin_client.post(
        "/api/sessions",
        json={
            "mode": "bonus",
            "game_slug": "bobs-27",
            "variant": "classic",
            "visits": [0] * 5,
        },
    )
    assert bonus.status_code == 200, bonus.get_json()
    with app.app_context():
        assert ChallengeCycle.query.one().program_started_at is None

    challenge = admin_client.post(
        "/api/sessions", json={"week": 1, "visits": [3] * 20}
    )
    assert challenge.status_code == 200, challenge.get_json()
    with app.app_context():
        assert ChallengeCycle.query.one().program_started_at == today


def test_week_date_overrides_drive_the_calendar(app):
    with app.app_context():
        user = _admin_user()
        cycle = ensure_cycle(user, date.today())
        base = date(2026, 1, 5)
        cycle.start_date = base
        cycle.week_dates = [
            (base + timedelta(weeks=index + (2 if index >= 1 else 0))).isoformat()
            for index in range(24)
        ]
        assert cycle.week_start(1) == base
        assert cycle.week_start(2) == base + timedelta(weeks=3)
        assert cycle.week_end(2) == base + timedelta(weeks=3, days=6)
        assert cycle.week_for(base) == 1
        assert cycle.week_for(base + timedelta(weeks=2)) == 1  # gap before week 2
        assert cycle.week_for(base + timedelta(weeks=3)) == 2
        assert cycle.scheduled_end == cycle.week_end(24)


def test_migration_adds_cycle_columns_and_backfills_started_at(app, admin_client):
    response = admin_client.post(
        "/api/sessions", json={"week": 1, "visits": [3] * 20}
    )
    assert response.status_code == 200
    with app.app_context():
        attempt = PlaySession.query.one()
        played = attempt.played_at
        with db.engine.begin() as connection:
            connection.execute(
                text("ALTER TABLE challenge_cycles DROP COLUMN skipped_weeks")
            )
            connection.execute(
                text("ALTER TABLE challenge_cycles DROP COLUMN week_dates")
            )
            connection.execute(
                text("ALTER TABLE challenge_cycles DROP COLUMN program_started_at")
            )
        db.session.expire_all()

        _ensure_schema()

        columns = {
            column["name"]
            for column in inspect(db.engine).get_columns("challenge_cycles")
        }
        assert {"program_started_at", "week_dates", "skipped_weeks"} <= columns
        cycle = ChallengeCycle.query.one()
        assert cycle.program_started_at == played
        assert cycle.week_dates is None
        assert cycle.skipped_weeks == []


def test_schema_verification_requires_the_cycle_columns(app):
    with app.app_context():
        with db.engine.begin() as connection:
            connection.execute(
                text("ALTER TABLE challenge_cycles DROP COLUMN skipped_weeks")
            )
        db.session.expire_all()
        with pytest.raises(RuntimeError, match="flask migrate"):
            _verify_schema()
        _ensure_schema()
        _verify_schema()
