"""Per-user timezone handling for the daily gate and week boundaries."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import inspect, text

from app import _ensure_schema, _verify_schema
from app.extensions import db
from app.models import User, user_today


def test_user_today_uses_each_users_timezone():
    # 2026-12-13 23:30 UTC is already 2026-12-14 in Kiritimati (+14) and
    # still the 13th in London (GMT in December).
    from types import SimpleNamespace

    moment = datetime(2026, 12, 13, 23, 30, tzinfo=timezone.utc)
    london = SimpleNamespace(timezone="Europe/London")
    kiritimati = SimpleNamespace(timezone="Pacific/Kiritimati")
    assert user_today(london, moment) == date(2026, 12, 13)
    assert user_today(kiritimati, moment) == date(2026, 12, 14)
    assert user_today(SimpleNamespace(timezone="Not/AZone"), moment) == date(
        2026, 12, 13
    )


def test_user_can_change_timezone(app, admin_client):
    response = admin_client.post(
        "/account/timezone",
        data={"timezone": "Europe/London"},
        follow_redirects=True,
    )
    assert b"Timezone saved." in response.data
    with app.app_context():
        assert User.query.filter_by(email="admin@test.local").one().timezone == (
            "Europe/London"
        )

    page = admin_client.get("/account/password#timezone")
    assert b'value="Europe/London" selected' in page.data


def test_invalid_timezone_is_rejected(app, admin_client):
    response = admin_client.post(
        "/account/timezone",
        data={"timezone": "Not/AZone"},
        follow_redirects=True,
    )
    assert b"Choose a valid timezone." in response.data
    with app.app_context():
        assert User.query.filter_by(email="admin@test.local").one().timezone == "UTC"


def test_saved_attempt_uses_the_users_today(app, admin_client, monkeypatch):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").one()
        admin.timezone = "Pacific/Kiritimati"
        db.session.commit()

    monkeypatch.setattr(
        "app.api.user_today", lambda user: date(2026, 12, 14)
    )
    response = admin_client.post(
        "/api/sessions", json={"week": 1, "visits": [3] * 20}
    )
    assert response.status_code == 200, response.get_json()
    from app.models import PlaySession

    with app.app_context():
        assert PlaySession.query.one().played_at == date(2026, 12, 14)


def test_timezone_clock_markup_shows_the_saved_zone(app, admin_client):
    page = admin_client.get("/account/password#timezone")
    assert page.status_code == 200
    assert b"data-timezone-clock" in page.data
    assert b'data-zone="UTC"' in page.data
    assert b'data-hand="h"' in page.data
    assert b"data-tz-date" in page.data
    assert b"data-tz-ampm" in page.data

    admin_client.post(
        "/account/timezone", data={"timezone": "Europe/London"}, follow_redirects=True
    )
    page = admin_client.get("/account/password#timezone")
    assert b'data-zone="Europe/London"' in page.data


def test_timezone_clock_uses_twelve_hour_time(app, admin_client, monkeypatch):
    moment = datetime(2026, 1, 1, 0, 5, 9, tzinfo=timezone.utc)

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment.astimezone(tz)

    monkeypatch.setattr("app.auth.datetime", FixedDatetime)

    page = admin_client.get("/account/password")
    assert re.search(
        rb"data-tz-h>12</span>:<span data-tz-m>05</span>"
        rb"<small>:<span data-tz-s>09</span></small>"
        rb'<small class="timezone-meridiem" data-tz-ampm>AM<',
        page.data,
    )

    moment = datetime(2026, 1, 1, 17, 7, 3, tzinfo=timezone.utc)
    page = admin_client.get("/account/password")
    assert re.search(
        rb"data-tz-h>5</span>:<span data-tz-m>07</span>"
        rb"<small>:<span data-tz-s>03</span></small>"
        rb'<small class="timezone-meridiem" data-tz-ampm>PM<',
        page.data,
    )


def test_migration_adds_timezone_defaulting_to_utc(app):
    with app.app_context():
        with db.engine.begin() as connection:
            connection.execute(text("ALTER TABLE users DROP COLUMN timezone"))
        db.session.expire_all()

        _ensure_schema()

        columns = {
            column["name"] for column in inspect(db.engine).get_columns("users")
        }
        assert "timezone" in columns
        assert User.query.one().timezone == "UTC"


def test_schema_verification_requires_the_timezone_column(app):
    with app.app_context():
        with db.engine.begin() as connection:
            connection.execute(text("ALTER TABLE users DROP COLUMN timezone"))
        db.session.expire_all()
        with pytest.raises(RuntimeError, match="flask migrate"):
            _verify_schema()
        _ensure_schema()
        _verify_schema()
