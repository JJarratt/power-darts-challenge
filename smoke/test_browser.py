"""End-to-end browser smoke tests.

Run explicitly with ``python -m pytest smoke`` after installing Playwright
and Chromium. Kept outside ``tests/`` so the fast unit suite never needs a
browser. Each test starts from a fresh server with an empty seeded database.
"""

from __future__ import annotations

import os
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


@pytest.fixture(scope="session")
def base_url(tmp_path_factory):
    database = tmp_path_factory.mktemp("smoke") / "smoke.db"
    env = _server_env(database)
    for command in (
        ["migrate"],
        [
            "create-admin",
            EMAIL,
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


def test_outchart_tap_to_cycle_persists(page, base_url):
    page.goto(f"{base_url}/outchart")
    # Pills run ascending and start scrolled fully left (2–32 tappable),
    # while 170–160 remains the selected pill for the chart at the top.
    pills = page.locator(".outchart-pills .pillbtn")
    expect(pills.first).to_have_text("2–32")
    expect(pills.first).to_be_in_viewport()
    expect(page.locator(".outchart-pills .pillbtn.is-active")).to_have_text("170–160")
    expect(page.locator("[data-pill-scroll]")).to_have_count(0)

    # Tapping the first pill jumps straight to the low bands.
    pills.first.click()
    page.wait_for_timeout(600)
    expect(page.locator("#out-32")).to_be_in_viewport()
    page.evaluate("window.scrollTo(0, 0)")

    row = page.locator("#out-68")
    expect(row).to_contain_text("T20")
    expect(row).to_contain_text("D4")

    row.click()
    expect(row).to_contain_text("T18")
    expect(row).to_contain_text("D7")

    page.reload()
    expect(page.locator("#out-68")).to_contain_text("T18")

    page.locator("#out-68").click()
    expect(page.locator("#out-68")).to_contain_text("T16")

    page.locator("#out-68").click()
    expect(page.locator("#out-68")).to_contain_text("T20")
    expect(page.locator("#out-68")).to_contain_text("D4")


def test_timezone_clock_follows_the_saved_zone(page, base_url):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    page.goto(f"{base_url}/account/password#timezone")
    page.select_option("#timezone-select", "Pacific/Kiritimati")
    page.click("button:has-text('Save timezone')")
    page.wait_for_url(f"{base_url}/account/password#timezone")

    clock = page.locator("[data-timezone-clock]")
    expect(clock).to_have_attribute("data-zone", "Pacific/Kiritimati")

    def minutes_of_day(text):
        hours, minutes = text.split(":")[:2]
        return int(hours) * 60 + int(minutes)

    shown = page.locator(".timezone-digital").inner_text()
    expected = datetime.now(ZoneInfo("Pacific/Kiritimati"))
    shown_minutes = minutes_of_day(shown)
    expected_minutes = expected.hour * 60 + expected.minute
    assert abs(shown_minutes - expected_minutes) <= 1

    expect(page.locator("[data-tz-date]")).to_have_text(
        expected.strftime("%a %m/%d/%y")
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
