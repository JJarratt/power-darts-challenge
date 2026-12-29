"""End-to-end route, auth, invite and API tests."""

from __future__ import annotations

from datetime import date, timedelta

from app.cycles import ensure_cycle, monday_of, next_monday, reset_cycle
from app.extensions import db
from app.games import GAME_BY_SLUG, VISITS_PER_SESSION
from app.models import ChallengeCycle, DartSet, Invite, PlaySession, User
from app.stats import (
    build_snapshot,
    dart_set_breakdown,
    filter_by_dart_set,
    load_sessions,
)


def _perfect(choice=3):
    return [choice] * VISITS_PER_SESSION


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_login_required(client):
    response = client.get("/")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_admin_login_and_pages(admin_client):
    for path in (
        "/",
        "/games",
        "/program",
        "/week/1",
        "/week/13",
        "/play/1",
        "/play/game/bobs-27",
        "/history",
        "/progress",
        "/about",
        "/admin/",
        "/admin/users",
        "/admin/invites",
        "/account/password",
    ):
        response = admin_client.get(path)
        assert response.status_code == 200, path


def test_manifest_and_service_worker(client):
    manifest = client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    assert manifest.mimetype == "application/manifest+json"
    worker = client.get("/sw.js")
    assert worker.status_code == 200
    assert worker.headers["Service-Worker-Allowed"] == "/"


def test_theme_defaults_to_dracula(app, client, admin_client):
    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        assert user.theme == "dracula"

    page = admin_client.get("/play/1")
    assert b'data-theme="dracula"' in page.data
    assert b'<meta name="theme-color" content="#282A36">' in page.data

    # Anonymous pages render the default theme too.
    client.post("/logout")
    login = client.get("/login")
    assert b'data-theme="dracula"' in login.data


def test_theme_choice_is_validated_and_scoped(app, admin_client):
    saved = admin_client.post(
        "/account/theme", data={"theme": "dracula"}, follow_redirects=True
    )
    assert b"Theme saved." in saved.data

    rejected = admin_client.post(
        "/account/theme", data={"theme": "neon-unicorn"}, follow_redirects=True
    )
    assert b"Choose a valid theme." in rejected.data
    with app.app_context():
        assert User.query.filter_by(email="admin@test.local").one().theme == "dracula"


def test_manifest_uses_theme_colors(client, admin_client):
    anonymous = client.get("/manifest.webmanifest").get_json()
    assert anonymous["theme_color"] == "#282A36"
    assert anonymous["background_color"] == "#282A36"

    logged_in = admin_client.get("/manifest.webmanifest").get_json()
    assert logged_in["theme_color"] == "#282A36"
    assert logged_in["name"] == "Power Darts Challenge"


def test_mvgreen_theme_applies_everywhere(app, admin_client):
    from app.themes import THEMES, resolve_theme

    assert [theme.slug for theme in THEMES] == ["dracula", "mvgreen", "steel"]
    assert resolve_theme("dracula").label == "Purple Dracula"
    assert resolve_theme("mvgreen").label == "Green Machine"
    assert resolve_theme("bogus").slug == "dracula"
    assert resolve_theme(None).slug == "dracula"

    saved = admin_client.post(
        "/account/theme", data={"theme": "mvgreen"}, follow_redirects=True
    )
    assert b"Theme saved." in saved.data
    with app.app_context():
        assert User.query.filter_by(email="admin@test.local").one().theme == "mvgreen"

    page = admin_client.get("/play/1")
    assert b'data-theme="mvgreen"' in page.data
    assert b'<meta name="theme-color" content="#080A08">' in page.data

    manifest = admin_client.get("/manifest.webmanifest").get_json()
    assert manifest["theme_color"] == "#080A08"
    assert manifest["background_color"] == "#080A08"

    account = admin_client.get("/account/password")
    assert b'id="appearance"' in account.data
    assert b"Green Machine" in account.data
    assert b'value="mvgreen"' in account.data
    assert b'value="dracula"' in account.data


def test_steel_light_theme(app, admin_client):
    from app.themes import resolve_theme

    theme = resolve_theme("steel")
    assert theme.label == "Blue Steeltip"
    assert theme.color_scheme == "light"
    assert theme.background_color == "#F4F7FB"

    saved = admin_client.post(
        "/account/theme", data={"theme": "steel"}, follow_redirects=True
    )
    assert b"Theme saved." in saved.data
    with app.app_context():
        assert User.query.filter_by(email="admin@test.local").one().theme == "steel"

    page = admin_client.get("/play/1")
    assert b'data-theme="steel"' in page.data
    assert b'<meta name="theme-color" content="#F4F7FB">' in page.data
    assert b'<meta name="color-scheme" content="light">' in page.data

    manifest = admin_client.get("/manifest.webmanifest").get_json()
    assert manifest["theme_color"] == "#F4F7FB"
    assert manifest["background_color"] == "#F4F7FB"

    # Dark themes keep the dark colour scheme declaration.
    admin_client.post("/account/theme", data={"theme": "dracula"})
    dark = admin_client.get("/play/1")
    assert b'<meta name="color-scheme" content="dark">' in dark.data

    account = admin_client.get("/account/password")
    assert b"Blue Steeltip" in account.data
    assert b'value="steel"' in account.data


def test_settings_layout_groups_profile_and_password_at_the_bottom(admin_client):
    page = admin_client.get("/account/password")
    assert page.status_code == 200
    html = page.data
    markers = (
        b'id="appearance"',
        b'id="dart-sets"',
        b'id="timezone"',
        b'id="challenge-cycle"',
        b'id="profile"',
        b'id="change-password"',
    )
    positions = [html.index(marker) for marker in markers]
    assert positions == sorted(positions)

    actions_start = html.index(b'id="account-actions"')
    assert html.index(b'id="challenge-cycle"') < actions_start
    profile_at = html.index(b'id="profile"', actions_start)
    password_at = html.index(b'id="change-password"', actions_start)
    assert profile_at < password_at
    assert b'<div class="section grid-2" id="account-actions">' in html


def test_save_session_scores_server_side(app, admin_client):
    payload = {"week": 1, "visits": _perfect(3)}
    response = admin_client.post("/api/sessions", json=payload)
    assert response.status_code == 200
    body = response.get_json()
    assert body["ok"] is True
    assert body["session"]["points"] == 300
    assert body["session"]["secondary"] == 60
    assert body["pb"]["is_pb"] is True

    with app.app_context():
        session = PlaySession.query.one()
        assert session.points == 300
        assert session.week_index == 1
        assert session.game_slug == "double-trouble"
        assert session.mode == "challenge"
        assert session.cycle_id is not None

    page = admin_client.get("/week/1")
    assert b"300" in page.data


def test_double_trouble_week_shows_checkout_stats_and_callouts(app, admin_client):
    first = [2] * 20
    first[0] = 3
    first[15] = 0
    second = [1] * 20
    second[0] = 2
    second[15] = 0
    for visits in (first, second):
        response = admin_client.post(
            "/api/sessions", json={"week": 1, "visits": visits}
        )
        assert response.status_code == 200, response.get_json()

    page = admin_client.get("/week/1")
    assert b"Average doubles" in page.data
    assert b"Checkout" in page.data
    assert b"stat-grid--checkout" in page.data
    assert (
        page.data.index(b"Checkout")
        < page.data.index(b"Average doubles")
        < page.data.index(b"All-time best")
        < page.data.index(b"Last played")
    )
    assert b"49%" in page.data
    assert b"stat-value--nowrap" in page.data
    assert b"Best double: D1" in page.data
    assert b"(5 hits from 6 darts)" in page.data
    assert b"Opportunity: D16" in page.data
    assert b"(0 hits from 6 darts)" in page.data

    play = admin_client.get("/play/1")
    assert b"Checkout 49%" in play.data


def test_last_played_date_filter_uses_month_first_format(app):
    assert app.jinja_env.filters["datefmt_mdy"](date(2026, 12, 14)) == "Dec 14 2026"
    assert app.jinja_env.filters["datefmt_mdy"](date(2026, 3, 5)) == "Mar 5 2026"
    assert app.jinja_env.filters["datefmt_mdy"](None) is None


def test_games_2_to_9_show_best_outs_instead_of_checkout(app, admin_client):
    first = admin_client.post(
        "/api/sessions", json={"week": 1, "visits": _perfect(3)}
    )
    assert first.status_code == 200, first.get_json()
    second = admin_client.post(
        "/api/sessions", json={"week": 2, "visits": _perfect(1)}
    )
    assert second.status_code == 200, second.get_json()

    page = admin_client.get("/week/2")
    assert (
        page.data.index(b"Best outs")
        < page.data.index(b"Average outs")
        < page.data.index(b"All-time best")
        < page.data.index(b"Last played")
    )
    assert b'stat-label">Checkout<' not in page.data
    assert b"Darts thrown" not in page.data

    play = admin_client.get("/play/2")
    assert b'id="darts-thrown-chip"' not in play.data
    assert b"Darts thrown" not in play.data
    assert b'id="checkout-chip"' not in play.data


def test_bobs27_checkout_chips_are_variant_specific_and_card_combined(app, admin_client):
    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        db.session.add(
            PlaySession(
                user_id=user.id,
                game_slug="bobs-27",
                mode="bonus",
                variant="classic",
                played_at=date(2026, 1, 5),
                points=0,
                secondary=9,
                visits=[3, 3, 3],
                darts_thrown=9,
            )
        )
        db.session.add(
            PlaySession(
                user_id=user.id,
                game_slug="bobs-27",
                mode="bonus",
                variant="negative",
                played_at=date(2026, 1, 6),
                points=0,
                secondary=20,
                visits=[1] * 20 + [3],
                darts_thrown=63,
            )
        )
        db.session.commit()

    card_page = admin_client.get("/games")
    assert b"Checkout 42%" in card_page.data

    play = admin_client.get("/play/game/bobs-27")
    assert b"Checkout 100%" in play.data
    negative_play = admin_client.get("/play/game/bobs-27?variant=negative")
    assert b"Checkout 33%" in negative_play.data

    progress = admin_client.get("/progress")
    assert b"Checkout 42%" not in progress.data


def test_cricket_mpr_chip_shows_on_card_and_play(app, admin_client):
    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        for marks in (48, 42, 39):
            db.session.add(
                PlaySession(
                    user_id=user.id,
                    game_slug="cricket-count-up",
                    mode="bonus",
                    played_at=date(2026, 1, 6),
                    points=marks,
                    secondary=21,
                    visits=[[3, 3, 3]] * 6 + [[2, 0, 0]],
                    darts_thrown=21,
                )
            )
        db.session.commit()

    card_page = admin_client.get("/games")
    assert b"MPR 6.1" in card_page.data

    play = admin_client.get("/play/game/cricket-count-up")
    assert b'id="mpr-chip"' in play.data
    assert b"MPR 6.1" in play.data
    assert b"id=\"checkout-chip\"" not in play.data

    progress = admin_client.get("/progress")
    assert b"MPR 6.1" not in progress.data


def test_cricket_mpr_chip_shows_zero_without_attempts(app, admin_client):
    play = admin_client.get("/play/game/cricket-count-up")
    assert b"MPR 0.0" in play.data


def test_games_10_to_12_week_stats_use_special_first_tile(app, admin_client):
    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        switch_visits = [[0, 0, 0] for _ in range(20)]
        switch_visits[1] = [5, 5, 5]
        switch_visits[2] = [5, 5, 5]
        switch_visits[3] = [5, 5, 2]
        db.session.add(
            PlaySession(
                user_id=user.id,
                game_slug="switch-hitter",
                mode="challenge",
                played_at=date.today(),
                points=0,
                secondary=8,
                visits=switch_visits,
                darts_thrown=60,
            )
        )
        db.session.add(
            PlaySession(
                user_id=user.id,
                game_slug="bully-bully",
                mode="challenge",
                played_at=date.today(),
                points=0,
                secondary=20,
                visits=[[0, 2, 5] for _ in range(20)],
                darts_thrown=60,
            )
        )
        treble_visits = [[0, 0, 0] for _ in range(20)]
        treble_visits[4] = [5, 5, 5]
        db.session.add(
            PlaySession(
                user_id=user.id,
                game_slug="trebles-for-show",
                mode="challenge",
                played_at=date.today(),
                points=0,
                secondary=3,
                visits=treble_visits,
                darts_thrown=60,
            )
        )
        db.session.commit()

    import re

    cases = [
        (10, "171s", "Average trebles", "2"),
        (11, "Miss rate", "Average bullseyes", "33%"),
        (12, "180s", "Average trebles", "1"),
    ]
    for week, first_label, second_label, value in cases:
        page = admin_client.get(f"/week/{week}")
        labels = re.findall(
            r'class="stat-label">([^<]+)</span>', page.data.decode()
        )
        assert labels == [first_label, second_label, "All-time best", "Last played"]
        assert b"stat-grid--checkout" in page.data
        assert b'stat-label">Max<' not in page.data
        assert f">{value}</strong>".encode() in page.data

    # Play view has no 171s/180s/Miss chip for these games.
    admin_client.post("/api/sessions", json={"week": 1, "visits": _perfect(3)})
    play = admin_client.get("/play/10")
    assert b'id="checkout-chip"' not in play.data
    assert b'id="darts-thrown-chip"' not in play.data


def test_double_trouble_tied_best_uses_plural_wording(app, admin_client):
    visits = [1, 1, 0, 0, 0, 2, 1, 1, 0, 1, 0, 2, 0, 1, 0, 0, 0, 0, 2, 0]
    response = admin_client.post(
        "/api/sessions", json={"week": 1, "visits": visits}
    )
    assert response.status_code == 200, response.get_json()
    page = admin_client.get("/week/1")
    assert b"Best doubles: D6, D12, D19 \xe2\x80\x94 67%" in page.data
    assert b"(2 hits from 3 darts)" in page.data
    assert b"Opportunity:" not in page.data
    assert b"Opportunities:" not in page.data


def test_best_attempt_counts(app, admin_client):
    admin_client.post("/api/sessions", json={"week": 1, "visits": _perfect(0)})
    admin_client.post("/api/sessions", json={"week": 1, "visits": _perfect(2)})
    with app.app_context():
        assert PlaySession.query.count() == 2
    page = admin_client.get("/week/1")
    assert b"200" in page.data


def test_api_rejects_bad_payloads(admin_client):
    assert admin_client.post("/api/sessions", json={}).status_code == 400
    assert (
        admin_client.post(
            "/api/sessions", json={"week": 99, "visits": _perfect(3)}
        ).status_code
        == 400
    )
    assert (
        admin_client.post(
            "/api/sessions", json={"week": 1, "visits": _perfect(3)[:5]}
        ).status_code
        == 400
    )
    assert (
        admin_client.post(
            "/api/sessions", json={"week": 1, "visits": [9] * VISITS_PER_SESSION}
        ).status_code
        == 400
    )


def test_daily_gate_locks_other_weeks_until_weekly_game_saved(admin_client):
    locked = admin_client.post("/api/sessions", json={"week": 2, "visits": _perfect(3)})
    assert locked.status_code == 403

    program = admin_client.get("/program")
    assert b"is-locked" in program.data
    assert b"Locked" in program.data
    week_two = admin_client.get("/week/2")
    assert b"Locked today" in week_two.data

    current = admin_client.post("/api/sessions", json={"week": 1, "visits": _perfect(2)})
    assert current.status_code == 200

    unlocked = admin_client.post("/api/sessions", json={"week": 2, "visits": _perfect(3)})
    assert unlocked.status_code == 200
    assert unlocked.get_json()["session"]["week"] == 2
    assert b"Locked today" not in admin_client.get("/program").data


def test_casual_mode_is_not_supported(admin_client):
    response = admin_client.post(
        "/api/sessions",
        json={
            "mode": "casual",
            "game_slug": "double-trouble",
            "visits": _perfect(3),
        },
    )
    assert response.status_code == 400
    with admin_client.application.app_context():
        assert PlaySession.query.count() == 0


def test_bonus_games_page_only_lists_bonus_games(admin_client):
    page = admin_client.get("/games")
    assert page.status_code == 200
    assert b"Bonus Games" in page.data
    assert b"Bob" in page.data
    assert b"Cricket Count Up" in page.data
    assert b"Double Trouble" not in page.data
    assert b"Play casual" not in page.data


def test_cricket_count_up_saves_in_bonus_mode(app, admin_client):
    visits = [[3, 3, 3]] * 6 + [[2, 2, 2]]
    response = admin_client.post(
        "/api/sessions",
        json={"mode": "bonus", "game_slug": "cricket-count-up", "visits": visits},
    )
    assert response.status_code == 200, response.get_json()
    payload = response.get_json()
    assert payload["session"]["points"] == 60
    assert payload["session"]["secondary"] == 21
    assert payload["pb"]["is_pb"] is True
    assert payload["pb"]["max"] == 60

    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        snapshot = build_snapshot(user)
        cricket = next(
            item
            for item in snapshot["bonus_games"]
            if item["game"].slug == "cricket-count-up"
        )
        assert cricket["best_points"] == 60
        assert cricket["darts_thrown"] == 21

    page = admin_client.get("/play/game/cricket-count-up")
    assert page.status_code == 200
    assert b'data-game="cricket-count-up"' in page.data
    assert b'"pad": "cricket"' in page.data
    assert b'"scoreUnit": "marks"' in page.data

    # A treble bull is not a real shot, so the API rejects it.
    bad = admin_client.post(
        "/api/sessions",
        json={
            "mode": "bonus",
            "game_slug": "cricket-count-up",
            "visits": [[0, 0, 0]] * 6 + [[3, 0, 0]],
        },
    )
    assert bad.status_code == 400


def test_bullseye_count_up_saves_in_bonus_mode(app, admin_client):
    visits = [[25, 0, 0], [50, 50, 0], [0, 0, 0]]
    response = admin_client.post(
        "/api/sessions",
        json={"mode": "bonus", "game_slug": "bullseye-count-up", "visits": visits},
    )
    assert response.status_code == 200, response.get_json()
    payload = response.get_json()
    assert payload["session"]["points"] == 125
    assert payload["session"]["secondary"] == 2
    assert payload["pb"]["is_pb"] is True
    # An open-ended game has no maximum to show next to the PB.
    assert payload["pb"]["max"] is None

    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        snapshot = build_snapshot(user)
        bullseye = next(
            item
            for item in snapshot["bonus_games"]
            if item["game"].slug == "bullseye-count-up"
        )
        assert bullseye["best_points"] == 125
        assert bullseye["darts_thrown"] == 9

    page = admin_client.get("/play/game/bullseye-count-up")
    assert page.status_code == 200
    assert b'data-game="bullseye-count-up"' in page.data
    assert b'"openEnded": true' in page.data

    # The attempt only ends on a round that misses every dart.
    unfinished = admin_client.post(
        "/api/sessions",
        json={
            "mode": "bonus",
            "game_slug": "bullseye-count-up",
            "visits": [[25, 0, 0]],
        },
    )
    assert unfinished.status_code == 400
    # Nothing can follow the busting round.
    extra = admin_client.post(
        "/api/sessions",
        json={
            "mode": "bonus",
            "game_slug": "bullseye-count-up",
            "visits": [[25, 0, 0], [0, 0, 0], [50, 0, 0]],
        },
    )
    assert extra.status_code == 400


def test_darts_thrown_counts_actual_darts():
    standard = GAME_BY_SLUG["double-trouble"]
    assert standard.darts_for_visits(_perfect(3)) == 60

    darts = GAME_BY_SLUG["switch-hitter"]
    assert darts.darts_for_visits([[5, 5, 5]] * VISITS_PER_SESSION) == 60

    two_dart = GAME_BY_SLUG["tons-up"]
    visits = [2] + [3] * (VISITS_PER_SESSION - 1)
    assert two_dart.darts_for_visits(visits) == 59

    bob = GAME_BY_SLUG["bobs-27"]
    assert bob.darts_for_visits([0] * 5) == 15
    assert bob.darts_for_visits([0] * 21) == 63


def test_darts_thrown_stats_and_history(app, admin_client):
    challenge = admin_client.post(
        "/api/sessions", json={"week": 1, "visits": _perfect(3)}
    )
    assert challenge.status_code == 200
    bonus = admin_client.post(
        "/api/sessions",
        json={
            "mode": "bonus",
            "game_slug": "bobs-27",
            "variant": "classic",
            "visits": [0] * 5,
        },
    )
    assert bonus.status_code == 200

    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        snapshot = build_snapshot(user)
        assert snapshot["darts_thrown"] == 75
        assert snapshot["cycle_darts_thrown"] == 60
        double = next(
            item for item in snapshot["games"] if item["game"].slug == "double-trouble"
        )
        assert double["darts_thrown"] == 60
        bob = next(
            item
            for item in snapshot["bonus_games"]
            if item["game"].slug == "bobs-27"
        )
        assert bob["variant_stats"]["classic"]["darts_thrown"] == 15

    progress = admin_client.get("/progress")
    assert b"Darts thrown" in progress.data
    assert b"75" in progress.data
    history = admin_client.get("/history")
    assert b'data-label="Darts">60' in history.data
    assert b'data-label="Darts">15' in history.data


def test_progress_shows_24_week_bar_and_chart_axis_labels(app, admin_client):
    saved = admin_client.post(
        "/api/sessions", json={"week": 1, "visits": _perfect(3)}
    )
    assert saved.status_code == 200, saved.get_json()

    progress = admin_client.get("/progress")
    assert progress.status_code == 200
    assert b"24-week challenge" in progress.data
    assert b"1 / 24 weeks" in progress.data
    assert b"Personal best coverage" not in progress.data
    assert b"chart-axis-label" in progress.data
    assert b">300</text>" in progress.data


def test_bobs_27_classic_partial_and_negative(app, admin_client):
    classic = admin_client.post(
        "/api/sessions",
        json={
            "mode": "bonus",
            "game_slug": "bobs-27",
            "variant": "classic",
            "visits": [0, 0, 0, 0, 0],
        },
    )
    assert classic.status_code == 200, classic.get_json()
    classic_body = classic.get_json()
    assert classic_body["session"]["points"] == -3
    assert classic_body["session"]["ended_reason"] == "bust"

    negative = admin_client.post(
        "/api/sessions",
        json={
            "mode": "bonus",
            "game_slug": "bobs-27",
            "variant": "negative",
            "visits": [0] * 21,
        },
    )
    assert negative.status_code == 200, negative.get_json()
    assert negative.get_json()["session"]["points"] == -443

    with app.app_context():
        assert PlaySession.query.count() == 2


def test_bonus_attempts_keep_their_own_stats(app, admin_client):
    response = admin_client.post(
        "/api/sessions",
        json={
            "mode": "bonus",
            "game_slug": "bobs-27",
            "variant": "classic",
            "visits": [3] * 21,
        },
    )
    assert response.status_code == 200
    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        snapshot = build_snapshot(user)
        bob = next(
            entry for entry in snapshot["bonus_games"] if entry["game"].slug == "bobs-27"
        )
        assert bob["variant_stats"]["classic"]["best_points"] == 1437
        assert snapshot["sessions_count"] == 1
        assert snapshot["program_score"] == 0

    page = admin_client.get("/games")
    assert b"Bob" in page.data
    assert b"1,437" in page.data


def test_attempt_delete_is_isolated_between_users(app, admin_client):
    created = admin_client.post(
        "/api/sessions", json={"week": 1, "visits": _perfect(3)}
    )
    session_id = created.get_json()["session"]["id"]

    admin_client.post(
        "/admin/users",
        data={
            "email": "player@test.local",
            "username": "player",
            "password": "player-password",
            "is_admin": "",
        },
    )
    with app.app_context():
        player = User.query.filter_by(email="player@test.local").one()
        player.must_change_password = False
        db.session.commit()
    admin_client.post("/logout")

    login = admin_client.post(
        "/login",
        data={"email": "player@test.local", "password": "player-password"},
    )
    assert login.status_code == 302

    response = admin_client.post(f"/session/{session_id}/delete")
    assert response.status_code == 404
    with app.app_context():
        assert PlaySession.query.count() == 1


def test_invite_flow(app, admin_client):
    response = admin_client.post(
        "/admin/invites", data={"email": "new@test.local", "days": "14"}
    )
    assert response.status_code == 302

    with app.app_context():
        invite = Invite.query.one()
        token = invite.token
        assert invite.email == "new@test.local"

    admin_client.post("/logout")

    page = admin_client.get(f"/invite/{token}")
    assert page.status_code == 200

    created = admin_client.post(
        f"/invite/{token}",
        data={
            "username": "newbie",
            "email": "new@test.local",
            "password": "newbie-password",
            "confirm": "newbie-password",
        },
    )
    assert created.status_code == 302

    with app.app_context():
        user = User.query.filter_by(username="newbie").one()
        assert user.cycles
        assert Invite.query.one().used_at is not None

    reuse = admin_client.get(f"/invite/{token}")
    assert reuse.status_code == 410


def test_used_invite_rejected(app, client):
    from app.models import utcnow

    with app.app_context():
        used = Invite(
            token="used-token",
            expires_at=utcnow() + timedelta(days=1),
            used_at=utcnow(),
        )
        expired = Invite(
            token="expired-token",
            expires_at=utcnow() - timedelta(days=1),
        )
        db.session.add_all([used, expired])
        db.session.commit()

    assert client.get("/invite/used-token").status_code == 410
    assert client.get("/invite/expired-token").status_code == 410
    assert client.get("/invite/missing-token").status_code == 404


def test_non_admin_cannot_reach_admin(app, client):
    with app.app_context():
        user = User(email="plain@test.local", username="plain")
        user.set_password("plain-password")
        db.session.add(user)
        db.session.commit()

    client.post(
        "/login",
        data={"email": "plain@test.local", "password": "plain-password"},
    )
    assert client.get("/admin/").status_code == 403
    assert client.get("/program").status_code == 200


def test_delete_session(app, admin_client):
    created = admin_client.post(
        "/api/sessions", json={"week": 1, "visits": _perfect(3)}
    )
    session_id = created.get_json()["session"]["id"]
    response = admin_client.post(f"/session/{session_id}/delete", follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert PlaySession.query.count() == 0


def test_unknown_page_has_styled_error(admin_client):
    response = admin_client.get("/nope")
    assert response.status_code == 404
    assert b"404" in response.data


def test_secondary_unit_filter(app):
    fmt = app.jinja_env.filters["secondary"]
    doubles = GAME_BY_SLUG["double-trouble"]
    assert fmt(0, doubles) == "0 doubles"
    assert fmt(1, doubles) == "1 double"
    assert fmt(6, doubles) == "6 doubles"
    assert fmt(12, GAME_BY_SLUG["bully-bully"]) == "12 bullseyes"
    assert fmt(1, GAME_BY_SLUG["sweet-16"]) == "1 out"


def test_cycle_auto_rolls_after_week_24(app):
    today = date.today()
    with app.app_context():
        user = User(email="cycle@test.local", username="cycle")
        user.set_password("cycle-password")
        start = monday_of(today) - timedelta(weeks=24)
        cycle = ChallengeCycle(
            user=user,
            number=1,
            start_date=start,
            program_started_at=start,
            program_sequence=list(GAME_BY_SLUG),
        )
        db.session.add_all([user, cycle])
        db.session.commit()

        active = ensure_cycle(user, today)
        assert active.number == 2
        assert active.start_date == monday_of(today)
        assert cycle.end_date == start + timedelta(days=24 * 7 - 1)
        assert len(user.cycles) == 2


def test_manual_reset_archives_cycle_and_keeps_attempts(app, admin_client):
    admin_client.post("/api/sessions", json={"week": 1, "visits": _perfect(3)})
    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        old = user.cycle_on()
        start = next_monday()
        new = reset_cycle(user, start, date.today())
        db.session.commit()
        assert old.end_date == start - timedelta(days=1)
        assert new.start_date == start
        assert new.number == old.number + 1
        assert PlaySession.query.count() == 1
        assert PlaySession.query.one().cycle_id == old.id


def test_reset_route_schedules_next_monday(app, admin_client):
    start = next_monday()
    response = admin_client.post(
        "/account/challenge",
        data={"start_date": start.isoformat()},
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        dates = sorted(cycle.start_date for cycle in user.cycles)
        assert start in dates
        assert any(cycle.status == "scheduled" for cycle in user.cycles)


def test_cycle_status_property(app):
    today = date.today()
    with app.app_context():
        user = User(email="status@test.local", username="status")
        user.set_password("status-password")
        scheduled = ChallengeCycle(
            user=user, number=1, start_date=monday_of(today) + timedelta(weeks=1)
        )
        current = ChallengeCycle(
            user=user, number=2, start_date=monday_of(today) - timedelta(weeks=25)
        )
        complete = ChallengeCycle(
            user=user,
            number=3,
            start_date=monday_of(today) - timedelta(weeks=52),
            end_date=monday_of(today) - timedelta(weeks=25),
        )
        db.session.add_all([user, scheduled, current, complete])
        db.session.commit()
        assert scheduled.status == "scheduled"
        assert current.status == "current"
        assert complete.status == "complete"


def _add_set(client, name, weight=None):
    data = {"name": name}
    if weight is not None:
        data["weight_grams"] = str(weight)
    return client.post("/account/darts", data=data, follow_redirects=True)


def _enable_sets(client):
    return client.post(
        "/account/darts/toggle", data={"enabled": "1"}, follow_redirects=True
    )


def test_dart_set_form_placeholders(admin_client):
    page = admin_client.get("/account/password")
    assert b'placeholder="Black Widows"' in page.data
    assert b'placeholder="23"' in page.data


def test_dart_set_toggle_needs_a_set(admin_client):
    response = admin_client.post(
        "/account/darts/toggle", data={"enabled": "1"}, follow_redirects=True
    )
    assert b"Add at least one dart set" in response.data
    page = admin_client.get("/account/password")
    assert b'aria-checked="false"' in page.data
    assert b"Add at least one dart set to enable this." in page.data


def test_add_default_dart_set_and_enable_play_dropdown(app, admin_client):
    response = _add_set(admin_client, "Target 22g", 22)
    assert b"Added Target 22g." in response.data

    with app.app_context():
        dart_set = DartSet.query.one()
        assert dart_set.name == "Target 22g"
        assert dart_set.weight_grams == 22
        assert dart_set.is_default is True
        assert dart_set.user.dart_sets_enabled is False

    _enable_sets(admin_client)

    with app.app_context():
        assert User.query.filter_by(email="admin@test.local").one().dart_sets_enabled

    play = admin_client.get("/play/1")
    assert b'id="dart-set-select"' in play.data
    assert b"Target 22g" in play.data
    assert b"22g" in play.data


def test_decimal_dart_weight_and_range(app, admin_client):
    response = _add_set(admin_client, "Bunting", 18.5)
    assert b"Added Bunting." in response.data

    with app.app_context():
        dart_set = DartSet.query.one()
        assert dart_set.weight_grams == 18.5
        assert dart_set.label == "Bunting · 18.5g"
        assert dart_set.weight_display == "18.5"
        set_id = dart_set.id

    _enable_sets(admin_client)

    # The play dropdown shows no "(default)" suffix; the account page does
    # show the Default designation.
    play = admin_client.get("/play/1")
    assert b"18.5g" in play.data
    assert b"(default)" not in play.data
    account = admin_client.get("/account/password")
    assert b"Default" in account.data
    assert b"18.5g" in account.data

    # The edit path also accepts decimals.
    admin_client.post(
        f"/account/darts/{set_id}/edit",
        data={"name": "Bunting", "weight_grams": "21.5"},
        follow_redirects=True,
    )
    with app.app_context():
        assert DartSet.query.one().weight_grams == 21.5

    # Weights outside 1-48g are rejected on both paths.
    response = _add_set(admin_client, "TooHeavy", 48.5)
    assert b"Added TooHeavy." not in response.data
    with app.app_context():
        assert DartSet.query.filter_by(name="TooHeavy").first() is None
    admin_client.post(
        f"/account/darts/{set_id}/edit",
        data={"name": "Bunting", "weight_grams": "0.5"},
        follow_redirects=True,
    )
    with app.app_context():
        assert DartSet.query.one().weight_grams == 21.5


def test_save_session_records_dart_set(app, admin_client):
    _add_set(admin_client, "Bunting 18G", 18)
    _enable_sets(admin_client)
    with app.app_context():
        set_id = DartSet.query.one().id

    response = admin_client.post(
        "/api/sessions",
        json={"week": 1, "visits": _perfect(3), "dart_set_id": set_id},
    )
    assert response.status_code == 200
    assert response.get_json()["session"]["dart_set"] == "Bunting 18G"

    with app.app_context():
        session = PlaySession.query.one()
        assert session.dart_set_id == set_id
        assert session.dart_set_name == "Bunting 18G"


def test_new_attempt_defaults_to_default_dart_set(app, admin_client):
    _add_set(admin_client, "Target 22g", 22)
    _enable_sets(admin_client)
    response = admin_client.post(
        "/api/sessions", json={"week": 1, "visits": _perfect(3)}
    )
    assert response.status_code == 200
    with app.app_context():
        session = PlaySession.query.one()
        assert session.dart_set_name == "Target 22g"


def test_cannot_use_another_players_dart_set(app, admin_client):
    _add_set(admin_client, "Target 22g", 22)
    _enable_sets(admin_client)
    with app.app_context():
        other = User(email="other@test.local", username="other")
        other.set_password("other-password")
        other_set = DartSet(user=other, name="Other 24g", is_default=True)
        db.session.add_all([other, other_set])
        db.session.commit()
        other_set_id = other_set.id

    response = admin_client.post(
        "/api/sessions",
        json={"week": 1, "visits": _perfect(3), "dart_set_id": other_set_id},
    )
    assert response.status_code == 400
    assert b"Dart set not found" in response.data


def test_deleting_last_set_turns_tracking_off(app, admin_client):
    _add_set(admin_client, "Target 22g", 22)
    _enable_sets(admin_client)
    with app.app_context():
        set_id = DartSet.query.one().id
    response = admin_client.post(
        f"/account/darts/{set_id}/delete", follow_redirects=True
    )
    assert b"Deleted Target 22g." in response.data
    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        assert user.dart_sets_enabled is False
        assert DartSet.query.count() == 0


def test_rename_set_updates_attempt_snapshot(app, admin_client):
    _add_set(admin_client, "Target 22g", 22)
    _enable_sets(admin_client)
    with app.app_context():
        set_id = DartSet.query.one().id
    admin_client.post(
        "/api/sessions",
        json={"week": 1, "visits": _perfect(3), "dart_set_id": set_id},
    )
    response = admin_client.post(
        f"/account/darts/{set_id}/edit",
        data={"name": "Target 24g", "weight_grams": "24"},
        follow_redirects=True,
    )
    assert b"Dart set updated." in response.data
    with app.app_context():
        session = PlaySession.query.one()
        assert session.dart_set_name == "Target 24g"


def test_history_and_progress_filter_by_dart_set(app, admin_client):
    _add_set(admin_client, "Target 22g", 22)
    _add_set(admin_client, "Bunting 18G", 18)
    _enable_sets(admin_client)
    with app.app_context():
        target = DartSet.query.filter_by(name="Target 22g").one()
        bunting = DartSet.query.filter_by(name="Bunting 18G").one()
        target_id, bunting_id = target.id, bunting.id

    admin_client.post(
        "/api/sessions",
        json={"week": 1, "visits": _perfect(3), "dart_set_id": target_id},
    )
    admin_client.post(
        "/api/sessions",
        json={"week": 1, "visits": _perfect(2), "dart_set_id": bunting_id},
    )

    all_rows = admin_client.get("/history")
    assert all_rows.data.count(b'data-label="Points"') == 2
    target_rows = admin_client.get("/history?dart_set=Target+22g")
    assert target_rows.data.count(b'data-label="Points"') == 1
    assert b">300<" in target_rows.data
    no_set_rows = admin_client.get("/history?dart_set=__none__")
    assert no_set_rows.data.count(b'data-label="Points"') == 0
    assert b"No attempts match this filter." in no_set_rows.data

    progress = admin_client.get("/progress?dart_set=Target+22g")
    assert progress.status_code == 200
    assert b"Dart sets" in progress.data
    assert b"Target 22g" in progress.data
    assert b"Bunting 18G" in progress.data

    with app.app_context():
        user = User.query.filter_by(email="admin@test.local").one()
        sessions = load_sessions(user.id)
        filtered = filter_by_dart_set(sessions, "Target 22g")
        snapshot = build_snapshot(user, sessions=filtered)
        assert snapshot["sessions_count"] == 1
        assert snapshot["darts_thrown"] == 60
        breakdown = dart_set_breakdown(sessions)
        assert {row["name"] for row in breakdown} == {"Target 22g", "Bunting 18G"}
        assert sum(row["attempts"] for row in breakdown) == 2


def test_progress_without_tracking_hides_set_filter(app, admin_client):
    page = admin_client.get("/progress")
    assert b'id="progress-dart-set"' not in page.data
    history = admin_client.get("/history")
    assert b'id="filter-dart-set"' not in history.data
