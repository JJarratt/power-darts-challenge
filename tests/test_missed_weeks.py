"""Missed-week detection, Skip and Resume."""

from __future__ import annotations

import re
from datetime import date, timedelta

from app.cycles import ensure_cycle, missed_weeks, monday_of
from app.extensions import db
from app.models import ChallengeCycle, PlaySession, User


def _admin() -> User:
    return User.query.filter_by(email="admin@test.local").one()


def _seed_gap(app, played_weeks=(1,)) -> tuple[int, date]:
    """Put the cycle in week 4 with attempts only in ``played_weeks``."""
    today = date.today()
    start = monday_of(today) - timedelta(weeks=3)
    with app.app_context():
        user = _admin()
        cycle = ensure_cycle(user, today)
        cycle.start_date = start
        cycle.program_started_at = start
        cycle.end_date = None
        cycle.week_dates = None
        cycle.skipped_weeks = []
        for week in played_weeks:
            db.session.add(
                PlaySession(
                    user_id=user.id,
                    cycle_id=cycle.id,
                    week_index=week,
                    game_slug="double-trouble",
                    mode="challenge",
                    played_at=start + timedelta(weeks=week - 1),
                    points=100,
                    secondary=20,
                    visits=[1] * 20,
                )
            )
        db.session.commit()
        return cycle.id, start


def test_home_card_offers_skip_and_resume_after_a_gap(app, admin_client):
    _seed_gap(app)
    page = admin_client.get("/")
    assert page.status_code == 200
    assert b"You missed Weeks 2\xe2\x80\x933" in page.data
    assert b"Resume from Week 2" in page.data
    assert b"Skip weeks" in page.data
    # Resume is the recommended action: first in the card and styled primary.
    assert page.data.index(b"Resume from Week 2") < page.data.index(b"Skip weeks")
    assert re.search(
        rb'class="btn btn-primary btn-sm"[^>]*>\s*Resume from Week 2', page.data
    )


def test_skip_locks_the_missed_weeks_and_clears_the_card(app, admin_client):
    cycle_id, _ = _seed_gap(app)
    response = admin_client.post("/challenge/gap/skip", follow_redirects=True)
    assert response.status_code == 200
    assert b"Skipped weeks 2\xe2\x80\x933." in response.data
    assert b"Resume from Week 2" not in response.data

    with app.app_context():
        cycle = db.session.get(ChallengeCycle, cycle_id)
        assert cycle.skipped_weeks == [2, 3]

    play = admin_client.get("/play/2", follow_redirects=False)
    assert play.status_code == 302
    assert "/week/2" in play.headers["Location"]
    week = admin_client.get("/week/2")
    assert b"This week was skipped" in week.data

    blocked = admin_client.post("/api/sessions", json={"week": 2, "visits": [3] * 20})
    assert blocked.status_code == 403
    assert blocked.get_json()["error"] == "That week was skipped."


def test_saving_in_the_current_week_auto_skips_the_gap(app, admin_client):
    cycle_id, _ = _seed_gap(app)
    response = admin_client.post(
        "/api/sessions", json={"week": 4, "visits": [3] * 20}
    )
    assert response.status_code == 200, response.get_json()
    with app.app_context():
        cycle = db.session.get(ChallengeCycle, cycle_id)
        assert cycle.skipped_weeks == [2, 3]
    page = admin_client.get("/")
    assert b"Resume from Week 2" not in page.data


def test_resume_pauses_the_calendar_at_the_first_missed_week(app, admin_client):
    cycle_id, start = _seed_gap(app)
    today = date.today()
    response = admin_client.post("/challenge/gap/resume", follow_redirects=True)
    assert response.status_code == 200
    assert b"Resumed the challenge at Week 2." in response.data

    with app.app_context():
        cycle = db.session.get(ChallengeCycle, cycle_id)
        assert cycle.skipped_weeks == []
        assert cycle.week_start(1) == start
        assert cycle.week_start(2) == monday_of(today)
        assert cycle.week_start(3) == monday_of(today) + timedelta(weeks=1)
        assert cycle.week_for(today) == 2
        assert cycle.scheduled_end == cycle.week_end(24)

    # Week 2 is now the current week and can be played.
    saved = admin_client.post(
        "/api/sessions", json={"week": 2, "visits": [3] * 20}
    )
    assert saved.status_code == 200, saved.get_json()


def test_a_missed_week_only_counts_once_the_week_is_complete(app):
    with app.app_context():
        user = _admin()
        cycle = ensure_cycle(user, date.today())
        cycle.start_date = date(2026, 1, 5)
        cycle.program_started_at = date(2026, 1, 5)
        db.session.flush()
        db.session.add(
            PlaySession(
                user_id=user.id,
                cycle_id=cycle.id,
                week_index=1,
                game_slug="double-trouble",
                mode="challenge",
                played_at=date(2026, 1, 5),
                points=100,
                secondary=20,
                visits=[1] * 20,
            )
        )
        db.session.commit()
        # Sunday of week 2: still current, not missed yet.
        assert missed_weeks(cycle, date(2026, 1, 18)) == []
        # Monday starts week 3; week 2 is now a completed missed week.
        assert missed_weeks(cycle, date(2026, 1, 19)) == [2]


def test_missed_week_page_explains_the_choice(app, admin_client):
    _seed_gap(app)
    page = admin_client.get("/week/2")
    assert b"This week was missed" in page.data
    assert b"Skip or Resume" in page.data

    play = admin_client.get("/play/2", follow_redirects=False)
    assert play.status_code == 302
    assert play.headers["Location"].endswith("/")


def test_invalid_attempt_does_not_auto_skip_the_gap(app, admin_client):
    cycle_id, _ = _seed_gap(app)
    response = admin_client.post(
        "/api/sessions", json={"week": 4, "visits": ["bad"] * 20}
    )
    assert response.status_code == 400
    with app.app_context():
        cycle = db.session.get(ChallengeCycle, cycle_id)
        assert cycle.skipped_weeks == []


def test_attempt_in_a_missed_week_is_rejected(app, admin_client):
    cycle_id, _ = _seed_gap(app)
    # Unlock the gate with a valid attempt in the current week? No: first
    # check the missed week itself is refused before that.
    response = admin_client.post(
        "/api/sessions", json={"week": 2, "visits": [3] * 20}
    )
    assert response.status_code == 403
    assert "Skip or Resume" in response.get_json()["error"]
    with app.app_context():
        cycle = db.session.get(ChallengeCycle, cycle_id)
        assert cycle.skipped_weeks == []
        assert (
            PlaySession.query.filter_by(cycle_id=cycle_id, week_index=2).count()
            == 0
        )


def test_activity_later_auto_skips_earlier_gaps(app, admin_client):
    cycle_id, _ = _seed_gap(app, played_weeks=(1, 4))
    page = admin_client.get("/")
    assert b"Resume from Week 2" not in page.data
    with app.app_context():
        cycle = db.session.get(ChallengeCycle, cycle_id)
        assert cycle.skipped_weeks == [2, 3]
