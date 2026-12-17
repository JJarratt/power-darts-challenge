"""Shared challenge week-lock state used by routes, API and templates."""

from __future__ import annotations

from datetime import date, timedelta

from app.cycles import challenge_week_states, ensure_cycle, monday_of
from app.extensions import db
from app.models import PlaySession, User, user_today


def _admin() -> User:
    return User.query.filter_by(email="admin@test.local").one()


def test_week_states_cover_gate_and_phase_locks(app):
    with app.app_context():
        user = _admin()
        today = user_today(user)
        cycle = ensure_cycle(user, today)
        states = challenge_week_states(user, cycle, today)

        assert states[1]["is_current"] is True
        assert states[1]["gate_locked"] is False
        assert states[1]["phase_locked"] is False
        assert states[1]["locked"] is False

        assert states[2]["phase_locked"] is False
        assert states[2]["gate_locked"] is True
        assert states[2]["locked"] is True

        assert states[13]["phase_locked"] is True
        assert states[13]["phase_message"].startswith("Phase 2 begins")
        assert states[13]["locked"] is True


def test_week_states_unlock_same_phase_after_today_attempt(app, admin_client):
    response = admin_client.post(
        "/api/sessions", json={"week": 1, "visits": [2] * 20}
    )
    assert response.status_code == 200, response.get_json()
    with app.app_context():
        user = _admin()
        today = user_today(user)
        cycle = ensure_cycle(user, today)
        states = challenge_week_states(user, cycle, today)

        assert states[1]["unlocked"] is True
        assert states[2]["gate_locked"] is False
        assert states[2]["locked"] is False
        assert states[13]["phase_locked"] is True
        assert states[13]["locked"] is True


def test_week_states_mark_missed_and_skipped_weeks_locked(app):
    with app.app_context():
        user = _admin()
        today = user_today(user)
        start = monday_of(today) - timedelta(weeks=3)
        cycle = ensure_cycle(user, today)
        cycle.start_date = start
        cycle.program_started_at = start
        cycle.end_date = None
        cycle.week_dates = None
        cycle.skipped_weeks = []
        db.session.add(
            PlaySession(
                user_id=user.id,
                cycle_id=cycle.id,
                week_index=1,
                game_slug="double-trouble",
                mode="challenge",
                played_at=start,
                points=100,
                secondary=20,
                visits=[1] * 20,
            )
        )
        db.session.commit()

        states = challenge_week_states(user, cycle, today)
        assert states[2]["missed"] is True
        assert states[2]["locked"] is True

        cycle.skipped_weeks = [2, 3]
        db.session.commit()
        states = challenge_week_states(user, cycle, today)
        assert states[2]["skipped"] is True
        assert states[2]["missed"] is False
        assert states[2]["locked"] is True
