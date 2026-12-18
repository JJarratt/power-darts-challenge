"""End-to-end browser smoke tests.

Run explicitly with ``python -m pytest smoke`` after installing Playwright
and Chromium. Kept outside ``tests/`` so the fast unit suite never needs a
browser. Each test starts from a fresh server with an empty seeded database.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect, sync_playwright  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EMAIL = "smoke@example.com"
PASSWORD = "smoke-pass-123"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _server_env(database: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": f"sqlite:///{database}",
            "SECRET_KEY": "smoke-test-only-secret-key-0123456789",
            "ADMIN_EMAIL": EMAIL,
            "ADMIN_PASSWORD": PASSWORD,
            "ADMIN_USERNAME": "smoke",
            "SESSION_COOKIE_SECURE": "0",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    return env


@pytest.fixture
def smoke_database(tmp_path):
    return tmp_path / "smoke.db"


@pytest.fixture
def base_url(smoke_database):
    database = smoke_database
    env = _server_env(database)
    for command in (
        ["migrate"],
        [
            "create-admin",
            EMAIL,
            "--password",
            PASSWORD,
            "--username",
            "smoke",
        ],
    ):
        subprocess.run(
            [sys.executable, "-m", "flask", "--app", "app", *command],
            cwd=ROOT,
            env=env,
            check=True,
            capture_output=True,
        )

    port = _free_port()
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "flask",
            "--app",
            "app",
            "run",
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 60
    while time.time() < deadline:
        if process.poll() is not None:
            break
        try:
            with urllib.request.urlopen(f"{url}/healthz", timeout=1) as response:
                if response.status == 200:
                    break
        except OSError:
            time.sleep(0.4)
    else:
        process.kill()
        pytest.fail(f"server did not start:\n{process.stdout.read().decode()}")

    if process.poll() is not None:
        pytest.fail(f"server exited:\n{process.stdout.read().decode()}")

    yield url
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()


@pytest.fixture(scope="session")
def playwright():
    with sync_playwright() as instance:
        yield instance


@pytest.fixture
def page(playwright, base_url):
    browser = playwright.chromium.launch()
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = context.new_page()
    page.goto(f"{base_url}/login")
    page.fill("input[name=email]", EMAIL)
    page.fill("input[name=password]", PASSWORD)
    page.click("input[type=submit]")
    page.wait_for_url(f"{base_url}/")
    yield page
    context.close()
    browser.close()


def test_player_can_save_and_route_is_locked_in(page, base_url):
    page.goto(f"{base_url}/play/1")
    expect(page.locator("#visit-step")).to_have_text("Visit 1 of 20")

    # Record a full attempt of misses with the keyboard, then commit it.
    for _ in range(20):
        page.keyboard.press("Enter")
    expect(page.locator("#visit-count")).to_have_text("20/20")
    page.click("#save-btn")
    page.wait_for_url(f"{base_url}/week/1*")
    expect(page.locator(".score")).to_contain_text("0")

    page.goto(f"{base_url}/history")
    row = page.locator("tbody tr").first
    expect(row).to_contain_text("Double Trouble")
    expect(row).to_contain_text("Delete")
    assert row.locator("a", has_text="Edit").count() == 0

    page.goto(f"{base_url}/program")
    with page.expect_navigation():
        page.select_option("#cycle-select", index=0)
    expect(page).to_have_url(re.compile(r".*/program\?cycle=\d+$"))


def test_admin_can_download_database_export(page, base_url):
    import zipfile

    page.goto(f"{base_url}/admin/")
    with page.expect_download() as download_info:
        page.get_by_role("button", name="Export database").click()
    download = download_info.value
    assert download.suggested_filename.startswith("power-darts-export-")
    assert download.suggested_filename.endswith(".zip")
    path = download.path()
    assert path
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
    assert {"manifest.txt", "users.csv", "play_sessions.csv"} <= names


def test_double_trouble_shows_checkout_stats(page, base_url):
    page.goto(f"{base_url}/week/1")
    labels = [
        text.strip().lower()
        for text in page.locator(".stat-grid--checkout .stat-label").all_inner_texts()
    ]
    assert labels == ["checkout", "average doubles", "all-time best", "last played"]
    week_styles = page.evaluate("""() => {
        const nowrap = document.querySelector('.stat-value--nowrap');
        const grid = document.querySelector('.stat-grid--checkout');
        return {
            whiteSpace: nowrap && getComputedStyle(nowrap).whiteSpace,
            gridDisplay: grid && getComputedStyle(grid).display,
        };
    }""")
    assert week_styles == {"whiteSpace": "nowrap", "gridDisplay": "grid"}
    all_time = page.locator(".stat", has_text="All-time best").locator(
        ".stat-value--nowrap"
    )
    expect(all_time).to_contain_text("0/300")
    last_played = page.locator(".stat", has_text="Last played").locator(
        ".stat-value--nowrap"
    )
    expect(last_played).not_to_be_empty()
    expect(page.get_by_text("Best double:")).to_have_count(0)

    page.goto(f"{base_url}/play/1")
    expect(page.locator("#checkout-chip")).to_contain_text("Checkout 0%")


def test_late_games_show_special_week_stats_tiles(page, base_url):
    expected = {
        10: ["171s", "average trebles", "all-time best", "last played"],
        11: ["miss rate", "average bullseyes", "all-time best", "last played"],
        12: ["180s", "average trebles", "all-time best", "last played"],
    }
    for week, labels in expected.items():
        page.goto(f"{base_url}/week/{week}")
        actual = [
            text.strip().lower()
            for text in page.locator(
                ".stat-grid--checkout .stat-label"
            ).all_inner_texts()
        ]
        assert actual == labels


def test_bobs27_checkout_chip_on_card_and_play(page, base_url):
    page.goto(f"{base_url}/games")
    card = page.locator("article.game-card", has_text="Bob's 27")
    expect(card).to_contain_text("Checkout 0%")

    page.goto(f"{base_url}/play/game/bobs-27")
    expect(page.locator("#checkout-chip")).to_contain_text("Checkout 0%")

    # Classic busts after five missed doubles; the pad truncates and saves.
    for _ in range(5):
        page.locator(".choice-btn[data-value='0']").click()
        page.locator("#record-btn").click()
    expect(page.locator("#visit-count")).to_have_text("5/21")
    expect(page.locator("#save-btn")).to_be_enabled()
    page.locator("#save-btn").click()
    page.wait_for_url(f"{base_url}/games")


def test_outchart_tap_to_cycle_persists(page, base_url, smoke_database):
    page.goto(f"{base_url}/outchart")
    # Pills run ascending and start scrolled fully left (2–32 tappable),
    # while 170–160 remains the selected pill for the chart at the top.
    pills = page.locator(".outchart-pills .pillbtn")
    expect(pills.first).to_have_text("2–32")
    expect(pills.first).to_be_in_viewport()
    expect(page.locator(".outchart-pills .pillbtn.is-active")).to_have_text("170–160")
    expect(page.locator("[data-pill-scroll]")).to_have_count(0)
    for bogey in (159, 162, 163, 165, 166, 168, 169):
        expect(page.locator(f"#out-{bogey}")).to_have_count(0)

    # Score badges use one colour, and Bull shares the Double colours.
    colours = page.evaluate("""() => {
        const style = (el) => {
          const s = getComputedStyle(el);
          return [s.backgroundColor, s.color];
        };
        const badges = [...document.querySelectorAll('.outchart-out')]
          .map((el) => style(el).join('|'));
        const single = document.querySelector('.dart.is-s');
        const pillFontSizes = [...document.querySelectorAll('.outchart-out, .dart')]
          .map((el) => getComputedStyle(el).fontSize);
        const pillHeights = [...document.querySelectorAll('.outchart-out, .dart')]
          .map((el) => el.offsetHeight);
        const pillFonts = [...document.querySelectorAll('.outchart-out, .dart')]
          .map((el) => getComputedStyle(el).fontFamily);
        return {
          badgeColours: [...new Set(badges)],
          bull: style(document.querySelector('.dart.is-bull')),
          double: style(document.querySelector('.dart.is-d')),
          treble: style(document.querySelector('.dart.is-t')),
          singleText: single.textContent,
          singleFontSize: getComputedStyle(single).fontSize,
          outFontSize: getComputedStyle(document.querySelector('.outchart-out')).fontSize,
          pillFontSizes: [...new Set(pillFontSizes)],
          pillHeights: [...new Set(pillHeights)],
          pillFonts: [...new Set(pillFonts)],
          pillWeights: [...new Set([...document.querySelectorAll('.outchart-out, .dart')]
            .map((el) => getComputedStyle(el).fontWeight))],
        };
    }""")
    assert len(colours["badgeColours"]) == 1
    assert colours["bull"] == colours["double"]
    assert colours["bull"] != colours["treble"]
    assert not colours["singleText"].startswith("S")
    assert colours["singleFontSize"] == colours["outFontSize"]
    assert colours["pillFontSizes"] == ["16px"]
    assert colours["pillHeights"] == [38]
    assert len(colours["pillFonts"]) == 1
    assert colours["pillFonts"][0].startswith("Inter")
    assert colours["pillWeights"] == ["700"]

    # Tapping the first pill jumps straight to the low bands; the ribbon stays
    # at its initial position and selection rather than following the scroll.
    pills.first.click()
    page.wait_for_timeout(600)
    expect(page.locator("#out-32")).to_be_in_viewport()
    expect(page.locator(".outchart-pills .pillbtn.is-active")).to_have_text("170–160")
    assert page.evaluate("document.querySelector('.outchart-pills').scrollLeft") == 0
    page.evaluate("window.scrollTo(0, 0)")

    row = page.locator("#out-68")
    expect(row).to_contain_text("T20")
    expect(row).to_contain_text("D4")

    row.click()
    expect(row).to_contain_text("T12")
    expect(row).to_contain_text("D16")

    page.reload()
    expect(page.locator("#out-68")).to_contain_text("T12")

    page.locator("#out-68").click()
    expect(page.locator("#out-68")).to_contain_text("T18")
    expect(page.locator("#out-68")).to_contain_text("D7")

    page.locator("#out-68").click()
    expect(page.locator("#out-68")).to_contain_text("T16")
    expect(page.locator("#out-68")).to_contain_text("D10")

    page.locator("#out-68").click()
    expect(page.locator("#out-68")).to_have_attribute(
        "aria-label", "68, S18 BULL. Activate to change route."
    )

    page.locator("#out-68").click()
    expect(page.locator("#out-68")).to_contain_text("T20")
    expect(page.locator("#out-68")).to_contain_text("D4")

    expected_themes = {
        "dracula": {
            "out": "rgb(130, 87, 201)",
            "single": "rgb(244, 242, 238)",
            "double": "rgb(139, 233, 253)",
            "treble": "rgb(198, 58, 74)",
        },
        "mvgreen": {
            "out": "rgb(15, 157, 60)",
            "single": "rgb(233, 246, 230)",
            "double": "rgb(183, 245, 0)",
            "treble": "rgb(179, 42, 32)",
        },
        "steel": {
            "out": "rgb(20, 35, 66)",
            "single": "rgb(255, 255, 255)",
            "double": "rgb(30, 90, 138)",
            "treble": "rgb(180, 35, 24)",
        },
    }
    try:
        for slug, colours in expected_themes.items():
            page.goto(f"{base_url}/account/password")
            page.locator(f'input[name="theme"][value="{slug}"]').check(force=True)
            page.locator('form[action="/account/theme"] button').click()
            page.wait_for_url(re.compile(r".*/account/password.*"))
            page.goto(f"{base_url}/outchart")
            styles = page.evaluate("""() => {
                const style = (selector) => {
                    const el = document.querySelector(selector);
                    const computed = getComputedStyle(el);
                    return { bg: computed.backgroundColor, shadow: computed.boxShadow };
                };
                return {
                    out: style('.outchart-out'),
                    single: style('.dart.is-s'),
                    double: style('.dart.is-d'),
                    treble: style('.dart.is-t'),
                    bull: style('.dart.is-bull'),
                };
            }""")
            assert styles["out"]["bg"] == colours["out"]
            assert styles["single"]["bg"] == colours["single"]
            assert styles["double"]["bg"] == colours["double"]
            assert styles["treble"]["bg"] == colours["treble"]
            assert styles["bull"]["bg"] == colours["double"]
            if slug == "steel":
                assert "2px inset" in styles["single"]["shadow"]
    finally:
        import sqlite3

        with sqlite3.connect(smoke_database, timeout=10) as connection:
            connection.execute(
                "UPDATE users SET theme = 'dracula' WHERE email = ?",
                (EMAIL,),
            )


def test_quick_select_selected_double_applies_and_manual_cycle_clears(page, base_url):
    page.goto(f"{base_url}/account/password")
    panel = page.locator("#outchart")
    expect(panel).to_contain_text("Quick Select off")
    panel.get_by_role("button", name="D16", exact=True).click()
    page.wait_for_url(f"{base_url}/account/password#outchart")
    expect(panel).to_contain_text("Quick Select D16")
    expect(
        panel.get_by_role("button", name="D16", exact=True)
    ).to_have_attribute("aria-pressed", "true")

    page.goto(f"{base_url}/outchart")
    row = page.locator("#out-68")
    expect(row).to_contain_text("T12")
    expect(row).to_contain_text("D16")

    # Manual cycling moves to the next route in priority order and clears Quick Select.
    row.click()
    expect(row).to_contain_text("T18")
    expect(row).to_contain_text("D7")
    page.goto(f"{base_url}/account/password")
    panel = page.locator("#outchart")
    expect(panel).to_contain_text("Quick Select off")

    # Clearing preferences asks for confirmation, then restores defaults.
    prompts = []
    page.on(
        "dialog",
        lambda dialog: (prompts.append(dialog.message), dialog.accept()),
    )
    panel.get_by_role("button", name="Clear all preferred routes").click()
    page.wait_for_url(f"{base_url}/account/password#outchart")
    assert prompts and prompts[0].startswith("Are you sure?")
    expect(page.locator(".flash")).to_contain_text(
        "All preferred outchart routes cleared"
    )

    page.goto(f"{base_url}/outchart")
    row = page.locator("#out-68")
    expect(row).to_contain_text("T20")
    expect(row).to_contain_text("D4")


def test_outchart_mobile_pills_are_full_bleed_and_flush(page, base_url):
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{base_url}/outchart")

    def metrics():
        return page.evaluate(
            """() => {
                const pills = document.querySelector('.outchart-pills');
                const firstPill = pills.querySelector('.pillbtn');
                const row = document.querySelector('.outchart-row');
                const header = document.querySelector('.site-header');
                const pillRect = pills.getBoundingClientRect();
                const pillStyle = getComputedStyle(pills);
                const headerRect = header.getBoundingClientRect();
                const rowRect = row.getBoundingClientRect();
                const firstPillRect = firstPill.getBoundingClientRect();
                return {
                    viewport: window.innerWidth,
                    left: pillRect.left,
                    right: pillRect.right,
                    top: pillRect.top,
                    pillLeftInset: firstPillRect.left - rowRect.left,
                    background: pillStyle.backgroundColor,
                    backgroundImage: pillStyle.backgroundImage,
                    overflow: document.documentElement.scrollWidth - window.innerWidth,
                    headerHeight: headerRect.height,
                    headerHidden: header.classList.contains('is-hidden'),
                    rootHidden: document.documentElement.classList.contains('site-header-hidden'),
                };
            }"""
        )

    initial = metrics()
    assert abs(initial["left"]) <= 1
    assert abs(initial["right"] - initial["viewport"]) <= 1
    assert abs(initial["pillLeftInset"]) <= 1
    assert initial["backgroundImage"] == "none"
    assert initial["background"] not in {"rgba(0, 0, 0, 0)", "transparent"}
    assert initial["overflow"] <= 1

    # Scroll down: the top header hides and the pill ribbon slides to top: 0.
    page.evaluate("window.scrollTo(0, 900)")
    expect(page.locator(".site-header")).to_have_class("site-header is-hidden")
    page.wait_for_timeout(350)
    scrolled = metrics()
    assert scrolled["headerHidden"] is True
    assert scrolled["rootHidden"] is True
    assert abs(scrolled["top"]) <= 1

    # Scroll back up a little: the header returns and the ribbon meets it flush.
    page.evaluate("window.scrollTo(0, 800)")
    page.wait_for_timeout(350)
    restored = metrics()
    assert restored["headerHidden"] is False
    assert restored["rootHidden"] is False
    assert abs(restored["top"] - restored["headerHeight"]) <= 1


def test_timezone_clock_follows_the_saved_zone(page, base_url):
    import re
    from datetime import datetime
    from zoneinfo import ZoneInfo

    page.goto(f"{base_url}/account/password")
    dart_sets = page.locator("#dart-sets").bounding_box()
    timezone_panel = page.locator("#timezone").bounding_box()
    cycle = page.locator("#challenge-cycle").bounding_box()
    profile = page.locator("#profile").bounding_box()
    password = page.locator("#change-password").bounding_box()
    assert dart_sets["y"] < timezone_panel["y"] < cycle["y"] < profile["y"]
    assert profile["x"] < password["x"]
    assert abs(profile["y"] - password["y"]) < 5

    page.select_option("#timezone-select", "Pacific/Kiritimati")
    page.click("button:has-text('Save timezone')")
    page.wait_for_url(f"{base_url}/account/password#timezone")

    clock = page.locator("[data-timezone-clock]")
    expect(clock).to_have_attribute("data-zone", "Pacific/Kiritimati")

    shown = page.locator(".timezone-digital").inner_text()
    match = re.search(r"(\d{1,2}):(\d{2}):(\d{2})\s*([AP]M)", shown)
    assert match, shown
    hour, minute, meridiem = int(match.group(1)), int(match.group(2)), match.group(4)
    assert 1 <= hour <= 12
    shown_minutes = (hour % 12 + (12 if meridiem == "PM" else 0)) * 60 + minute

    expected = datetime.now(ZoneInfo("Pacific/Kiritimati"))
    expected_minutes = expected.hour * 60 + expected.minute
    assert abs(shown_minutes - expected_minutes) <= 1

    expect(page.locator("[data-tz-date]")).to_have_text(
        expected.strftime("%a %m/%d/%y")
    )


def _put_cycle_in_gap(database: Path, weeks_back: int) -> None:
    """Rewind the seeded cycle so week 1 was played weeks_back weeks ago."""
    import sqlite3
    from datetime import date, timedelta

    today = date.today()
    start = today - timedelta(days=today.weekday(), weeks=weeks_back)
    with sqlite3.connect(database, timeout=10) as connection:
        user_id, cycle_id = connection.execute(
            "SELECT users.id, challenge_cycles.id "
            "FROM users JOIN challenge_cycles ON challenge_cycles.user_id = users.id "
            "ORDER BY challenge_cycles.number DESC LIMIT 1"
        ).fetchone()
        connection.execute(
            "UPDATE challenge_cycles SET start_date = ?, "
            "program_started_at = ?, week_dates = NULL, skipped_weeks = '[]'",
            (start.isoformat(), start.isoformat()),
        )
        cursor = connection.execute(
            "UPDATE play_sessions SET played_at = ? WHERE mode = 'challenge'",
            (start.isoformat(),),
        )
        if cursor.rowcount == 0:
            connection.execute(
                "INSERT INTO play_sessions ("
                "user_id, cycle_id, week_index, game_slug, mode, variant, "
                "dart_set_name, played_at, points, secondary, ended_reason, "
                "visits, darts_thrown, created_at"
                ") VALUES (?, ?, 1, 'double-trouble', 'challenge', '', '', ?, "
                "0, 0, 'complete', ?, 60, ?)",
                (
                    user_id,
                    cycle_id,
                    start.isoformat(),
                    "[0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]",
                    start.isoformat(),
                ),
            )


def test_missed_week_prompt_can_resume_or_skip(page, base_url, smoke_database):
    _put_cycle_in_gap(smoke_database, 3)
    page.goto(f"{base_url}/")
    card = page.locator(".gap-card")
    expect(card).to_be_visible()
    expect(card).to_contain_text("You missed Weeks 2–3")

    card.locator("button", has_text="Resume from Week 2").click()
    expect(page.locator(".flash")).to_contain_text("Resumed the challenge at Week 2.")
    expect(page.locator(".gap-card")).to_have_count(0)
    page.goto(f"{base_url}/week/2")
    expect(page.locator(".page-head")).to_contain_text("Week 2 of 24")

    _put_cycle_in_gap(smoke_database, 2)
    page.goto(f"{base_url}/")
    expect(page.locator(".gap-card")).to_contain_text("You missed Week 2")
    page.locator(".gap-card button", has_text="Skip week").click()
    expect(page.locator(".flash")).to_contain_text("Skipped week 2.")
    expect(page.locator(".gap-card")).to_have_count(0)

    page.goto(f"{base_url}/program")
    expect(page.locator(".week-tile").nth(1)).to_contain_text("Skipped")
    page.goto(f"{base_url}/week/2")
    expect(page.locator(".flash")).to_contain_text(
        "This week was skipped"
    )


def test_bullseye_open_ended_rounds_and_delete_confirmation(page, base_url):
    page.goto(f"{base_url}/play/game/bullseye-count-up")
    expect(page.locator("#visit-step")).to_have_text("Round 1")

    page.click('.dart-btn[data-value="25"]')
    page.click("#record-btn")
    expect(page.locator("#visit-step")).to_have_text("Round 2")

    for _ in range(3):
        page.click('.dart-btn[data-value="0"]')
    page.click("#record-btn")
    expect(page.locator("#save-btn")).to_be_enabled()
    page.click("#save-btn")
    page.wait_for_url(f"{base_url}/games")

    page.goto(f"{base_url}/history")
    row = page.locator("tbody tr", has_text="Bullseye Count Up").first
    expect(row).to_contain_text("Delete")

    # The delete confirmation is wired through data-confirm (CSP-safe).
    def accept_dialog(dialog):
        dialog.accept()

    page.once("dialog", accept_dialog)
    row.locator("button", has_text="Delete").click()
    page.wait_for_url(f"{base_url}/games")
    page.goto(f"{base_url}/history")
    expect(page.locator("tbody tr", has_text="Bullseye Count Up")).to_have_count(0)
