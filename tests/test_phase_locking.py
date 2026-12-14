"""Phase locking: Phase 2 waits for its dates; Phase 1 locks afterwards."""

from __future__ import annotations

from datetime import date, timedelta

from app.cycles import monday_of
from app.extensions import db
from app.models import PlaySession, User


def _move_cycle_start(app, weeks_ago: int) -> None:
    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        cycle = user.cycle_on()
        assert cycle is not None
        cycle.start_date = monday_of(date.today()) - timedelta(weeks=weeks_ago)
        cycle.program_started_at = cycle.start_date
        cycle.end_date = None
        db.session.commit()


def test_phase_2_locked_during_phase_1_even_after_gate_unlocks(app, admin_client):
    # Unlock today's gate with the current (Phase 1) weekly game.
    unlocked = admin_client.post("/api/sessions", json={"week": 1, "visits": [2] * 20})
    assert unlocked.status_code == 200

    # Phase 2 weeks stay locked by date, gate or no gate.
    blocked = admin_client.post("/api/sessions", json={"week": 13, "visits": [3] * 20})
    assert blocked.status_code == 403
    assert "Phase 2 begins" in blocked.get_json()["error"]

    play = admin_client.get("/play/13", follow_redirects=False)
    assert play.status_code == 302
    assert "/week/13" in play.headers["Location"]

    week_page = admin_client.get("/week/13")
    assert week_page.status_code == 200
    assert b"Phase 2 begins" in week_page.data
    assert b"Phase 2 locked" in week_page.data

    program = admin_client.get("/program")
    assert program.data.find(b"Phase 1") < program.data.find(b"Phase 2")
    assert b"is-locked" in program.data


def test_phase_2_current_locks_phase_1_and_program_reorders(app, admin_client):
    _move_cycle_start(app, 12)  # today is week 13

    current = admin_client.post("/api/sessions", json={"week": 13, "visits": [2] * 20})
    assert current.status_code == 200, current.get_json()

    # The gate now opens other Phase 2 weeks...
    phase2_other = admin_client.post(
        "/api/sessions", json={"week": 14, "visits": [3] * 20}
    )
    assert phase2_other.status_code == 200, phase2_other.get_json()

    # ...but Phase 1 is locked.
    blocked = admin_client.post("/api/sessions", json={"week": 1, "visits": [3] * 20})
    assert blocked.status_code == 403
    assert "Phase 1 is complete" in blocked.get_json()["error"]

    play = admin_client.get("/play/1", follow_redirects=False)
    assert play.status_code == 302
    assert "/week/1" in play.headers["Location"]

    week_page = admin_client.get("/week/1")
    # Weeks 1-12 had no attempts and are auto-skipped once Phase 2 activity exists.
    assert b"This week was skipped" in week_page.data
    assert b"Skipped" in week_page.data

    program = admin_client.get("/program")
    phase2_at = program.data.find("Phase 2 · weeks 13–24".encode())
    phase1_at = program.data.find("Phase 1 · weeks 1–12".encode())
    assert phase2_at != -1 and phase1_at != -1
    assert phase2_at < phase1_at


def test_saved_phase_1_attempt_cannot_be_edited_during_phase_2(app, admin_client):
    created = admin_client.post("/api/sessions", json={"week": 1, "visits": [3] * 20})
    session_id = created.get_json()["session"]["id"]
    assert created.get_json()["session"]["points"] == 300

    _move_cycle_start(app, 12)  # Phase 2 by date; week 1 attempt is Phase 1.

    blocked = admin_client.post(
        "/api/sessions", json={"session_id": session_id, "visits": [1] * 20}
    )
    assert blocked.status_code == 400
    assert "cannot be edited" in blocked.get_json()["error"]
    with app.app_context():
        assert db.session.get(PlaySession, session_id).points == 300
