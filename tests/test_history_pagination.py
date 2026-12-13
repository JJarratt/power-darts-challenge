"""History pagination regression tests."""

from __future__ import annotations

from app.extensions import db
from app.models import PlaySession, User


def test_history_pages_through_all_attempts(app, admin_client):
    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        cycle = user.cycle_on()
        assert cycle is not None
        db.session.add_all(
            PlaySession(
                user_id=user.id,
                cycle_id=cycle.id,
                week_index=1,
                game_slug="double-trouble",
                mode="challenge",
                points=index,
                secondary=index,
                visits=[3] * 20,
            )
            for index in range(105)
        )
        db.session.commit()

    first = admin_client.get("/history")
    assert first.status_code == 200
    assert first.data.count(b'data-label="Points"') == 100
    assert b"Showing 1" in first.data and b"of 105 attempts" in first.data
    assert b"page=2" in first.data

    second = admin_client.get("/history?page=2")
    assert second.status_code == 200
    assert second.data.count(b'data-label="Points"') == 5
    assert b"Showing 101" in second.data
    assert b"Page 2 of 2" in second.data
