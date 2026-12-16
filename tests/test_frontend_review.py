"""Static regression tests for frontend findings that need a browser to fail."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_JS = (ROOT / "app/static/js/app.js").read_text()
PLAY_JS = (ROOT / "app/static/js/play.js").read_text()
APP_CSS = (ROOT / "app/static/css/app.css").read_text()
OUTCHART_JS = (ROOT / "app/static/js/outchart.js").read_text()
SERVICE_WORKER = (ROOT / "app/static/sw.js").read_text()
TEMPLATES = list((ROOT / "app/templates").rglob("*.html"))


def test_no_inline_event_handlers_under_csp():
    offender_lines = []
    for template in TEMPLATES:
        for number, line in enumerate(template.read_text().splitlines(), start=1):
            if "onsubmit=" in line or "onchange=" in line:
                offender_lines.append(f"{template.relative_to(ROOT)}:{number}")
    assert offender_lines == []


def test_shared_js_handles_confirmations_and_filter_submission():
    assert "form[data-confirm]" in APP_JS
    assert "select[data-auto-submit]" in APP_JS
    assert "requestSubmit" in APP_JS


def test_play_pad_handles_bob_truncation_and_open_ended_state():
    assert "truncateAfterBust" in PLAY_JS
    assert "ensureOpenRound" in PLAY_JS
    assert 'visits.push(null)' in PLAY_JS
    # Bullseye must not initialise a fixed-size round array from the cap.
    assert "new Array(TOTAL).fill(null)" in PLAY_JS  # fixed games only, in else branch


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


def test_outchart_bull_uses_double_colours_and_badges_are_uniform():
    assert "--oc-bull-bg" not in APP_CSS
    assert "--oc-bull-fg" not in APP_CSS
    assert ".outchart-route .dart.is-bull" in APP_CSS
    assert ".outchart-route .dart.is-d,\n.outchart-route .dart.is-bull" in APP_CSS
    assert ".outchart-rows .outchart-row:nth-child(odd)" not in APP_CSS
    assert "--oc-out-a" not in APP_CSS
    assert "--oc-out-b" not in APP_CSS
    assert "--oc-out: #8257c9;" in APP_CSS
    # The JS re-render drops the S prefix the same way as the template.
    assert 'token.charAt(0) === "S" ? token.slice(1) : token' in OUTCHART_JS


def test_outchart_pills_use_inter_at_one_size_and_height():
    start = APP_CSS.index(".outchart-out {")
    end = APP_CSS.index("@media (prefers-reduced-motion: reduce)", start)
    section = APP_CSS[start:end]
    # Score badge and dart pills (incl. singles and Bull) share Inter 700,
    # one font size, and one fixed height at each breakpoint.
    assert section.count("font-family: var(--font-ui);") == 2
    assert section.count("font-weight: 700;") == 2
    assert section.count("height: 34px;") == 2
    assert ".outchart-out { font-size: 16px; height: 38px; }" in section
    assert "height: 38px;" in section
    assert "10.5px" not in section
    assert "var(--font-display)" not in section


def test_outchart_theme_token_colours_match_picked_variants():
    def block(selector):
        start = APP_CSS.index(selector)
        return APP_CSS[start : APP_CSS.index("\n}", start)]

    dracula = block(":root {")
    assert "--oc-double-bg: #8be9fd;" in dracula  # E: cyan doubles
    assert "--oc-double-fg: #20222e;" in dracula
    assert "--oc-single-bg: #f4f2ee;" in dracula  # white singles
    assert "--oc-treble-bg: #c63a4a;" in dracula

    mvgreen = block('[data-theme="mvgreen"]')
    assert "--oc-double-bg: #b7f500;" in mvgreen  # C: lime doubles
    assert "--oc-single-bg: #e9f6e6;" in mvgreen  # pale singles
    assert "--oc-treble-bg: #b32a20;" in mvgreen

    steel = block('[data-theme="steel"]')
    assert "--oc-double-bg: #1e5a8a;" in steel  # C: steel-blue doubles
    assert "--oc-double-fg: #fff;" in steel
    assert "--oc-single-bg: #ffffff;" in steel  # pure-white singles
    assert "--oc-treble-bg: #b42318;" in steel

    # Only Steeltip singles get the ring treatment (they are white on white).
    assert '[data-theme="steel"] .outchart-route .dart.is-s,' in APP_CSS
    assert '[data-theme="steel"] .outchart-route .dart.is-s25' in APP_CSS


def test_outchart_mobile_pills_are_full_bleed_and_follow_header_state():
    assert ":root.site-header-hidden { --outchart-sticky-top: 0px; }" in APP_CSS
    assert "width: 100vw;" in APP_CSS
    assert "margin-inline: calc(50% - 50vw);" in APP_CSS
    assert "--outchart-sticky-top" in APP_CSS
    assert "--site-header-height" in APP_JS
    assert "site-header-hidden" in APP_JS


def test_checkout_stats_use_nowrap_all_time_best_and_colour_callouts():
    macros = (ROOT / "app/templates/_macros.html").read_text()
    week = (ROOT / "app/templates/week.html").read_text()
    play = (ROOT / "app/templates/play.html").read_text()
    assert "value_class" in macros
    assert "stat-value--nowrap" in week
    assert "week-checkout-callouts" in week
    assert "checkout-callout is-best" in week
    assert "checkout-callout is-opportunity" in week
    assert "checkout-chip" in play
    assert "data-checkout-by-variant" in play
    assert "checkoutByVariant" in PLAY_JS
    assert ".stat-grid--checkout" in APP_CSS
    assert ".stat-value--nowrap" in APP_CSS
    assert ".checkout-callout.is-best" in APP_CSS
    assert ".checkout-callout.is-opportunity" in APP_CSS


def test_outchart_pill_ribbon_does_not_track_page_scroll():
    assert "IntersectionObserver" not in OUTCHART_JS
    assert "scrollPillIntoView" not in OUTCHART_JS
    assert "data-band-label" not in OUTCHART_JS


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
