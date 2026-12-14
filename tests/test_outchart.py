"""Outchart data, route selection and the preference column."""

from __future__ import annotations

import pytest
from sqlalchemy import inspect, text

from app import _ensure_schema, _verify_schema
from app.extensions import db
from app.models import User
from app.outchart import (
    band_label,
    chart,
    next_index,
    resolve_route,
    route_total,
    token_kind,
    token_value,
)


def test_chart_covers_every_out():
    data = chart()
    assert sorted(data.entries) == list(range(2, 171))
    assert sum(1 for entry in data.entries.values() if not entry.bogey) == 162
    assert data.bogeys == (159, 162, 163, 165, 166, 168, 169)


def test_bands_are_descending_with_friendly_labels():
    data = chart()
    assert [band.label for band in data.bands] == [
        "170–160",
        "150s",
        "140s",
        "130s",
        "120s",
        "110s",
        "100s",
        "90s",
        "80s",
        "70s",
        "60s",
        "33–59",
        "2–32",
    ]
    assert all(
        [entry.score for entry in band.entries]
        == sorted((entry.score for entry in band.entries), reverse=True)
        for band in data.bands
    )
    assert band_label(2, 32) == "2–32"
    assert band_label(160, 170) == "170–160"


def test_every_route_sums_to_its_score_and_alternatives_match_summary():
    data = chart()
    alternatives = 0
    for entry in data.entries.values():
        assert not entry.bogey or entry.routes == ()
        for route in entry.routes:
            assert route_total(route) == entry.score
        alternatives += len(entry.alternatives)
    assert alternatives == 79


def test_route_tokens_are_valid_and_typed():
    assert token_value("BULL") == 50
    assert token_value("25") == 25
    assert token_value("T20") == 60
    assert token_value("D16") == 32
    assert token_value("S10") == 10
    assert token_kind("BULL") == "bull"
    assert token_kind("25") == "s25"
    assert token_kind("T20") == "t"
    assert token_kind("D4") == "d"
    assert token_kind("S20") == "s"
    with pytest.raises(ValueError):
        token_value("Q20")


def test_route_selection_defaults_and_cycles():
    entry = chart().entries[68]
    assert entry.default == ("T20", "D4")
    assert [list(route) for route in entry.routes] == [
        ["T20", "D4"],
        ["T18", "D7"],
        ["T16", "D10"],
    ]
    assert resolve_route(entry, 0) == ("T20", "D4")
    assert resolve_route(entry, 2) == ("T16", "D10")
    # Unknown or malformed preferences fall back to the chart default.
    assert resolve_route(entry, 99) == ("T20", "D4")
    assert resolve_route(entry, -1) == ("T20", "D4")
    assert resolve_route(entry, "2") == ("T20", "D4")
    assert resolve_route(entry, True) == ("T20", "D4")

    assert next_index(entry, 0) == 1
    assert next_index(entry, 1) == 2
    assert next_index(entry, 2) == 0
    assert next_index(entry, 99) == 1

    single = chart().entries[2]  # D1 only
    assert next_index(single, 0) == 0
    assert resolve_route(chart().entries[159], 0) is None


def test_new_user_starts_with_no_custom_routes(app):
    with app.app_context():
        user = User(email="routes@test.local", username="routes")
        user.set_password("routes-password")
        db.session.add(user)
        db.session.commit()
        assert user.outchart_routes == {}


def test_migration_adds_outchart_routes_with_empty_default():
    from app import create_app
    from app.config import Config

    class MigrationConfig(Config):
        TESTING = True
        WTF_CSRF_ENABLED = False
        SECRET_KEY = "migration-test-secret-0123456789abcdef"
        ADMIN_EMAIL = "migrate@test.local"
        ADMIN_PASSWORD = "migrate-password"
        ADMIN_USERNAME = "migrate"
        SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"

    application = create_app(MigrationConfig)
    with application.app_context():
        with db.engine.begin() as connection:
            connection.execute(text("ALTER TABLE users DROP COLUMN outchart_routes"))
        db.session.expire_all()

        _ensure_schema()

        columns = {
            column["name"] for column in inspect(db.engine).get_columns("users")
        }
        assert "outchart_routes" in columns
        user = User.query.one()
        assert user.outchart_routes == {}


def test_schema_verification_requires_the_outchart_column(app):
    with app.app_context():
        with db.engine.begin() as connection:
            connection.execute(text("ALTER TABLE users DROP COLUMN outchart_routes"))
        db.session.expire_all()
        with pytest.raises(RuntimeError, match="flask migrate"):
            _verify_schema()
        _ensure_schema()
        _verify_schema()
