"""Outchart data, route selection and the preference column."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app import _verify_schema
from app.extensions import db
from app.models import User
from app.outchart import (
    apply_quick_select,
    band_label,
    chart,
    cycling_order,
    is_quick_select_active,
    next_index,
    quick_select_double,
    resolve_route,
    route_total,
    token_kind,
    token_label,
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
            assert not (
                len(route) == 3
                and route[0].startswith("S")
                and route[1].startswith("S")
                and route[2].startswith("D")
            )
            assert not (
                len(route) == 3
                and route[0].startswith("S")
                and route[1].startswith("T")
                and route[2].startswith("D")
            )
        alternatives += len(entry.alternatives)
    assert alternatives == 286


def test_every_score_in_the_40s_has_a_d20_route():
    data = chart()
    for score in range(40, 50):
        routes = data.entries[score].routes
        assert any(route[-1] == "D20" for route in routes), score


def test_50_prefers_single_10_double_20():
    entry = chart().entries[50]
    assert entry.default == ("S10", "D20")
    assert entry.routes == (
        ("S10", "D20"),
        ("T10", "D10"),
        ("S18", "D16"),
        ("BULL",),
    )
    assert resolve_route(entry, 0) == ("S10", "D20")


def test_37_has_a_single_1_d18_alternative():
    entry = chart().entries[37]
    assert ("S1", "D18") in entry.alternatives


def test_single_token_labels_drop_the_s_prefix():
    assert token_label("S20") == "20"
    assert token_label("S1") == "1"
    assert token_label("D20") == "D20"
    assert token_label("T20") == "T20"
    assert token_label("BULL") == "BULL"
    assert token_label("25") == "25"


def test_outchart_page_shows_bare_single_numbers(admin_client):
    page = admin_client.get("/outchart")
    row50 = _row_segment(page.data, 50)
    assert b">10<" in row50
    assert b">S10<" not in row50
    # Semantic token names remain available to assistive technology.
    assert b"50, S10 D20." in row50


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
        ["T12", "D16"],
        ["S18", "BULL"],
    ]
    assert resolve_route(entry, 0) == ("T20", "D4")
    assert resolve_route(entry, 2) == ("T16", "D10")
    assert resolve_route(entry, 3) == ("T12", "D16")
    assert resolve_route(entry, 4) == ("S18", "BULL")
    # Unknown or malformed preferences fall back to the chart default.
    assert resolve_route(entry, 99) == ("T20", "D4")
    assert resolve_route(entry, -1) == ("T20", "D4")
    assert resolve_route(entry, "2") == ("T20", "D4")
    assert resolve_route(entry, True) == ("T20", "D4")

    assert cycling_order(entry) == (0, 3, 1, 2, 4)
    assert next_index(entry, 0) == 3
    assert next_index(entry, 3) == 1
    assert next_index(entry, 1) == 2
    assert next_index(entry, 2) == 4
    assert next_index(entry, 4) == 0
    assert next_index(entry, 99) == 3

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


def test_schema_verification_requires_the_outchart_column(app):
    with app.app_context():
        with db.engine.begin() as connection:
            connection.execute(text("ALTER TABLE users DROP COLUMN outchart_routes"))
        db.session.expire_all()
        with pytest.raises(RuntimeError, match="fresh database"):
            _verify_schema()


def _row_segment(page: bytes, score: int) -> bytes:
    start = page.index(f'id="out-{score}"'.encode())
    following = page.find(b'id="out-', start + 1)
    return page[start:following] if following != -1 else page[start:]


def test_outchart_page_renders_defaults_bogeys_and_nav(admin_client):
    page = admin_client.get("/outchart")
    assert page.status_code == 200
    assert b'href="/outchart" class="is-active"' in page.data
    nav = page.data.split(b'class="nav"')[1].split(b"</nav>")[0]
    assert nav.index(b">Progress<") < nav.index(b'href="/outchart"') < nav.index(b">Admin<")
    assert "170–160".encode() in page.data
    assert "2–32".encode() in page.data
    # Pills run ascending (2–32 first) while the chart itself loads at 170.
    pills_at = page.data.index(b'nav class="outchart-pills"')
    first_pill = page.data.index('href="#band-2–32"'.encode(), pills_at)
    last_pill = page.data.index('href="#band-170–160"'.encode(), pills_at)
    assert pills_at < first_pill < last_pill
    assert b"data-pill-scroll" not in page.data

    row68 = _row_segment(page.data, 68)
    assert b"T20" in row68 and b"D4" in row68
    assert row68.count(b"is-empty") == 1  # two-dart route, one quiet slot
    assert b"68, T20 D4. Activate to change route." in row68

    row60 = _row_segment(page.data, 60)
    assert b"S20" in row60 and b"D20" in row60
    assert b"is-empty" in row60

    for bogey in chart().bogeys:
        assert f'id="out-{bogey}"'.encode() not in page.data
    assert b"no out" not in page.data
    assert b"Mock only" not in page.data


def test_cycle_endpoint_advances_and_persists(app, admin_client):
    first = admin_client.post(
        "/outchart/68/cycle",
        headers={"Accept": "application/json"},
    )
    assert first.status_code == 200
    body = first.get_json()
    assert body["index"] == 3
    assert body["route"] == ["T12", "D16"]
    assert body["custom"] is True

    page = admin_client.get("/outchart")
    row68 = _row_segment(page.data, 68)
    assert b"T12" in row68 and b"D16" in row68
    assert b"data-custom-dot" in row68

    second = admin_client.post(
        "/outchart/68/cycle", headers={"Accept": "application/json"}
    )
    assert second.get_json()["route"] == ["T18", "D7"]
    assert second.get_json()["index"] == 1

    third = admin_client.post(
        "/outchart/68/cycle", headers={"Accept": "application/json"}
    )
    assert third.get_json() == {
        "ok": True,
        "score": 68,
        "index": 2,
        "route": ["T16", "D10"],
        "custom": True,
    }

    fourth = admin_client.post(
        "/outchart/68/cycle", headers={"Accept": "application/json"}
    )
    assert fourth.get_json()["index"] == 4
    assert fourth.get_json()["route"] == ["S18", "BULL"]
    assert fourth.get_json()["custom"] is True

    fifth = admin_client.post(
        "/outchart/68/cycle", headers={"Accept": "application/json"}
    )
    assert fifth.get_json() == {
        "ok": True,
        "score": 68,
        "index": 0,
        "route": ["T20", "D4"],
        "custom": False,
    }
    with app.app_context():
        assert User.query.filter_by(email="admin@test.local").one().outchart_routes == {}


@pytest.mark.parametrize("score", [2, 159, 999])
def test_cycle_rejects_scores_without_alternatives(admin_client, score):
    response = admin_client.post(
        f"/outchart/{score}/cycle", headers={"Accept": "application/json"}
    )
    assert response.status_code == 404


def test_cycle_without_javascript_redirects_to_the_row(app, admin_client):
    response = admin_client.post("/outchart/68/cycle")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/outchart#out-68")
    with app.app_context():
        assert User.query.filter_by(email="admin@test.local").one().outchart_routes == {
            "68": 3
        }


def test_outchart_preferences_are_per_user(app, admin_client):
    admin_client.post(
        "/outchart/68/cycle", headers={"Accept": "application/json"}
    )
    with app.app_context():
        other = User(email="other@test.local", username="other")
        other.set_password("other-password")
        other.must_change_password = False
        db.session.add(other)
        db.session.commit()

    other_client = app.test_client()
    other_client.post(
        "/login", data={"email": "other@test.local", "password": "other-password"}
    )
    row68 = _row_segment(other_client.get("/outchart").data, 68)
    assert b"T20" in row68 and b"D4" in row68
    assert b"T18" not in row68


def test_quick_select_applies_selected_double():
    initial = {"170": 0}
    prefs = apply_quick_select(initial, chart(), "D16")
    assert quick_select_double(prefs) == "D16"
    assert is_quick_select_active(prefs)
    assert prefs["68"] == 3  # T12-D16
    for entry in chart().entries.values():
        if entry.bogey:
            continue
        if any(route[-1] == "D16" for route in entry.routes):
            resolved = resolve_route(entry, prefs.get(str(entry.score)))
            assert resolved[-1] == "D16", entry.score
        else:
            assert prefs.get(str(entry.score)) == initial.get(str(entry.score))
    assert apply_quick_select(prefs, chart(), "D16") == prefs


def test_quick_select_preserves_scores_without_selected_route():
    # 170 only finishes on the bull, so an existing stored preference is kept.
    prefs = apply_quick_select({"170": 0}, chart(), "D16")
    assert prefs["170"] == 0
    assert quick_select_double(prefs) == "D16"


def test_quick_select_endpoint_and_manual_cycle_clears_flag(app, admin_client):
    response = admin_client.post("/outchart/quick-select", data={"double": "D16"})
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/account/password#outchart")

    with app.app_context():
        prefs = User.query.filter_by(email="admin@test.local").one().outchart_routes
        assert quick_select_double(prefs) == "D16"
        assert prefs["68"] == 3

    account = admin_client.get("/account/password")
    assert b'id="outchart"' in account.data
    assert b"Quick Select D16" in account.data

    row68 = _row_segment(admin_client.get("/outchart").data, 68)
    assert b"T12" in row68 and b"D16" in row68

    cycled = admin_client.post(
        "/outchart/68/cycle", headers={"Accept": "application/json"}
    )
    assert cycled.get_json()["index"] == 1
    with app.app_context():
        prefs = User.query.filter_by(email="admin@test.local").one().outchart_routes
        assert quick_select_double(prefs) is None
        assert not is_quick_select_active(prefs)
        assert prefs["68"] == 1

    # Switching to a double with no route for 68 preserves that manual choice.
    admin_client.post("/outchart/quick-select", data={"double": "D20"})
    with app.app_context():
        prefs = User.query.filter_by(email="admin@test.local").one().outchart_routes
        assert quick_select_double(prefs) == "D20"
        assert prefs["68"] == 1

    admin_client.post("/outchart/quick-select", data={"double": ""})
    with app.app_context():
        prefs = User.query.filter_by(email="admin@test.local").one().outchart_routes
        assert quick_select_double(prefs) is None
        assert not is_quick_select_active(prefs)
        assert prefs["68"] == 1


def test_clear_outchart_preferences_restores_defaults(app, admin_client):
    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        user.outchart_routes = {"68": 3, "_quick_select": "D16"}
        db.session.commit()

    account = admin_client.get("/account/password")
    assert b"Clear all preferred routes" in account.data

    response = admin_client.post("/outchart/clear-preferences")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/account/password#outchart")
    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        assert user.outchart_routes == {}
        assert quick_select_double(user.outchart_routes) is None

    row68 = _row_segment(admin_client.get("/outchart").data, 68)
    assert b"T20" in row68 and b"D4" in row68
    assert b"T12" not in row68


def test_outchart_requires_login(client):
    response = client.get("/outchart")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]
