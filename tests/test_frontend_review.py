"""Static source invariants that cannot be checked from a running page.

Visual, computed-style and interaction checks live in ``smoke/test_browser.py``.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAY_JS = (ROOT / "app/static/js/play.js").read_text()
SERVICE_WORKER = (ROOT / "app/static/sw.js").read_text()
TEMPLATES = list((ROOT / "app/templates").rglob("*.html"))


def test_no_inline_event_handlers_under_csp():
    offender_lines = []
    for template in TEMPLATES:
        for number, line in enumerate(template.read_text().splitlines(), start=1):
            if "onsubmit=" in line or "onchange=" in line:
                offender_lines.append(f"{template.relative_to(ROOT)}:{number}")
    assert offender_lines == []


def test_saved_attempts_have_no_edit_affordance():
    macros = (ROOT / "app/templates/_macros.html").read_text()
    play = (ROOT / "app/templates/play.html").read_text()
    routes = (ROOT / "app/routes.py").read_text()

    assert ">Edit<" not in macros
    assert "edit_session" not in play
    assert "data-session-id" not in play
    assert "data-initial" not in play
    assert 'request.args.get("edit"' not in routes
    assert '"preserve"' not in (ROOT / "app/static/js/play.js").read_text()
    assert "initial_visits" not in routes


def test_gate_copy_is_phase_aware():
    home = (ROOT / "app/templates/home.html").read_text()
    week = (ROOT / "app/templates/week.html").read_text()
    assert "All challenge games in the current phase can be played today." in home
    assert "The other challenge games in this phase unlock" in week


def test_pending_save_is_dirty_until_success_allows_leave():
    assert "if (allowLeave) return false;\n    if (saving) return true;" in PLAY_JS


def test_cricket_has_one_dart_miss_control():
    assert '{ label: "Miss", code: 0, miss: true }' in PLAY_JS


def test_save_fetch_handles_non_json_and_session_redirects():
    assert "response.text()" in PLAY_JS
    assert "response.redirected" in PLAY_JS
    assert "session has expired" in PLAY_JS
    assert "response.json()" not in PLAY_JS


def test_service_worker_scopes_cache_cleanup_and_asset_fallback():
    assert 'key.startsWith("pdc-")' in SERVICE_WORKER
    assert "Response.error()" in SERVICE_WORKER
    fallback = SERVICE_WORKER.split("Static assets:")[1]
    assert 'caches.match("/static/offline.html")' not in fallback


def test_correct_cycle_and_phase_maxima_in_user_visible_copy():
    base = (ROOT / "app/templates/base.html").read_text()
    about = (ROOT / "app/templates/about.html").read_text()
    readme = (ROOT / "README.md").read_text()
    assert "{{ PROGRAM_MAX_POINTS|num }} points per cycle" in base
    assert "{{ PROGRAM_MAX_POINTS|num }} max per 24-week cycle" in about
    assert "Each twelve-routine phase offers 4,900 points" in readme
    assert "24-week cycle offers 9,800" in readme
