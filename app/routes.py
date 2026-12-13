"""Page routes."""

from __future__ import annotations

import json
from datetime import date

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_login import current_user, login_required

from .charts import line_chart
from .cycles import (
    ensure_cycle,
    gate_status,
    game_for_cycle_week,
    phase_locked_message,
    weekly_unlocked,
)
from .extensions import db
from .games import ALL_GAMES, GAME_BY_SLUG, GAMES, WEEKS, Game
from .models import ChallengeCycle, PlaySession
from .stats import (
    build_snapshot,
    cycle_choices,
    dart_set_breakdown,
    dart_set_options,
    filter_by_dart_set,
    game_stats,
    load_sessions,
)
from .themes import resolve_theme

bp = Blueprint("main", __name__)


def _cycle_for_request() -> ChallengeCycle:
    # Page GETs can trigger a lazy rollover. Commit it here so request teardown
    # cannot roll the new cycle back; API saves and manual resets own their
    # transactions separately.
    cycle = ensure_cycle(current_user)
    db.session.commit()
    return cycle


def _select_cycle(cycle_id: int | None = None) -> ChallengeCycle:
    active = _cycle_for_request()
    if not cycle_id:
        return active
    cycle = db.session.get(ChallengeCycle, cycle_id)
    if cycle is None or cycle.user_id != current_user.id:
        abort(404)
    return cycle


def _game_entry(snapshot: dict, game: Game) -> dict:
    return next(
        entry for entry in snapshot["all_games"] if entry["game"].slug == game.slug
    )


def _pb_by_variant(entry: dict) -> dict:
    game = entry["game"]
    if not game.variants:
        return {"": entry["best_points"]}
    return {
        key: data["best_points"] for key, data in entry["variant_stats"].items()
    }


def _dart_set_context(edit_session: PlaySession | None = None) -> dict:
    """Sets, feature flag and preselection for the score pad."""
    sets = sorted(
        current_user.dart_sets,
        key=lambda item: (not item.is_default, item.name.lower()),
    )
    selected = None
    if edit_session is not None and edit_session.dart_set_id:
        selected = next(
            (item for item in sets if item.id == edit_session.dart_set_id), None
        )
    if selected is None and edit_session is None:
        selected = next((item for item in sets if item.is_default), None)
    if selected is None and edit_session is None and sets:
        selected = sets[0]
    return {
        "dart_sets": sets,
        "dart_sets_enabled": bool(current_user.dart_sets_enabled and sets),
        "selected_dart_set_id": selected.id if selected else None,
        "selected_dart_set_name": edit_session.dart_set_name
        if edit_session is not None
        else "",
    }


@bp.get("/")
@login_required
def home():
    cycle = _cycle_for_request()
    snapshot = build_snapshot(current_user, cycle)
    active = snapshot["active"]
    game_stats_entry = _game_entry(snapshot, active["game"])
    gate = gate_status(current_user, cycle, snapshot["today"])
    return render_template(
        "home.html",
        snapshot=snapshot,
        active=active,
        game_stats=game_stats_entry,
        gate=gate,
        next_up=snapshot["next_up"],
    )


@bp.get("/week/<int:week>")
@login_required
def week(week: int):
    if not 1 <= week <= WEEKS:
        abort(404)
    selected = _select_cycle(request.args.get("cycle", type=int))
    snapshot = build_snapshot(current_user, selected)
    summary = snapshot["weeks"][week - 1]
    game = summary["game"]
    game_stats_entry = _game_entry(snapshot, game)
    active_cycle = _cycle_for_request()
    is_active = selected.id == active_cycle.id
    current = is_active and week == snapshot["current_week"]
    phase_message = (
        phase_locked_message(active_cycle, week, snapshot["today"])
        if is_active
        else None
    )
    locked = bool(phase_message) or (
        is_active
        and not current
        and not weekly_unlocked(current_user, active_cycle, snapshot["today"])
    )
    return render_template(
        "week.html",
        snapshot=snapshot,
        summary=summary,
        game=game,
        game_stats=game_stats_entry,
        cycle=selected,
        is_active_cycle=is_active,
        is_current=current,
        locked=locked,
        phase_locked=bool(phase_message),
        phase_message=phase_message,
        prev_week=week - 1 if week > 1 else None,
        next_week=week + 1 if week < WEEKS else None,
    )


@bp.get("/play/<int:week>")
@login_required
def play(week: int):
    if not 1 <= week <= WEEKS:
        abort(404)
    cycle = _cycle_for_request()
    snapshot = build_snapshot(current_user, cycle)
    summary = snapshot["weeks"][week - 1]
    game = summary["game"]

    edit_session = None
    initial_visits: list = []
    initial_variant = game.default_variant
    session_id = request.args.get("edit", type=int)
    if session_id:
        edit_session = db.session.get(PlaySession, session_id)
        if edit_session is None or edit_session.user_id != current_user.id:
            abort(404)
        if edit_session.mode != "challenge":
            return redirect(
                url_for(
                    "main.play_game",
                    slug=edit_session.game_slug,
                    mode=edit_session.mode,
                    edit=edit_session.id,
                )
            )
        if edit_session.week_index != week:
            return redirect(
                url_for(
                    "main.play",
                    week=edit_session.week_index,
                    cycle=edit_session.cycle_id,
                    edit=edit_session.id,
                )
            )
        if edit_session.cycle_id:
            selected = db.session.get(ChallengeCycle, edit_session.cycle_id)
            if selected is not None and selected.user_id == current_user.id:
                cycle = selected
                snapshot = build_snapshot(current_user, cycle)
                summary = snapshot["weeks"][week - 1]
                game = summary["game"]
        initial_visits = edit_session.visits or []
        initial_variant = edit_session.variant or game.default_variant

    phase_message = (
        phase_locked_message(cycle, week, snapshot["today"])
        if not edit_session
        else None
    )
    if phase_message:
        flash(phase_message, "info")
        return redirect(url_for("main.week", week=week, cycle=cycle.id))

    if (
        not edit_session
        and week != snapshot["current_week"]
        and not weekly_unlocked(current_user, cycle, snapshot["today"])
    ):
        flash("Play this week's challenge first to unlock the rest of today.", "info")
        return redirect(url_for("main.week", week=week, cycle=cycle.id))

    game_stats_entry = _game_entry(snapshot, game)
    return render_template(
        "play.html",
        mode="challenge",
        week=week,
        cycle=cycle,
        summary=summary,
        game=game,
        game_stats=game_stats_entry,
        config=game.config(),
        initial_visits=initial_visits,
        edit_session=edit_session,
        back_url=url_for("main.week", week=week, cycle=cycle.id),
        initial_variant=initial_variant,
        pb_by_variant=_pb_by_variant(game_stats_entry),
        **_dart_set_context(edit_session),
    )


@bp.get("/play/game/<slug>")
@login_required
def play_game(slug: str):
    game = GAME_BY_SLUG.get(slug)
    if game is None:
        abort(404)
    if not game.is_bonus:
        flash("Challenge games are played through the program.", "info")
        return redirect(url_for("main.program"))

    cycle = _cycle_for_request()
    snapshot = build_snapshot(current_user, cycle)

    edit_session = None
    initial_visits: list = []
    requested_variant = request.args.get("variant") or game.default_variant
    valid_variants = {item.key for item in game.variants}
    initial_variant = (
        requested_variant
        if requested_variant in valid_variants
        else game.default_variant
    )
    session_id = request.args.get("edit", type=int)
    if session_id:
        edit_session = db.session.get(PlaySession, session_id)
        if edit_session is None or edit_session.user_id != current_user.id:
            abort(404)
        if edit_session.mode == "challenge":
            return redirect(
                url_for(
                    "main.play",
                    week=edit_session.week_index,
                    cycle=edit_session.cycle_id,
                    edit=edit_session.id,
                )
            )
        if edit_session.mode != "bonus":
            flash("Casual play is no longer available.", "info")
            return redirect(url_for("main.history"))
        game = GAME_BY_SLUG.get(edit_session.game_slug, game)
        if not game.is_bonus:
            abort(404)
        initial_visits = edit_session.visits or []
        initial_variant = (
            (edit_session.variant or initial_variant)
            if game.variants
            else ""
        )

    game_stats_entry = _game_entry(snapshot, game)
    return render_template(
        "play.html",
        mode="bonus",
        week=None,
        cycle=cycle,
        summary=None,
        game=game,
        game_stats=game_stats_entry,
        config=game.config(),
        initial_visits=initial_visits,
        edit_session=edit_session,
        back_url=url_for("main.games"),
        initial_variant=initial_variant,
        pb_by_variant=_pb_by_variant(game_stats_entry),
        **_dart_set_context(edit_session),
    )


@bp.get("/games")
@login_required
def games():
    cycle = _cycle_for_request()
    snapshot = build_snapshot(current_user, cycle)
    bonus_games = snapshot["bonus_games"]
    return render_template(
        "games.html",
        snapshot=snapshot,
        bonus_games=bonus_games,
        bonus_attempts=sum(entry["attempts"] for entry in bonus_games),
        bonus_last_played=max(
            (entry["last_played"] for entry in bonus_games if entry["last_played"]),
            default=None,
        ),
    )


@bp.get("/program")
@login_required
def program():
    selected = _select_cycle(request.args.get("cycle", type=int))
    snapshot = build_snapshot(current_user, selected)
    return render_template(
        "program.html",
        snapshot=snapshot,
        cycle=selected,
        cycle_options=cycle_choices(snapshot),
    )


@bp.get("/history")
@login_required
def history():
    active = _cycle_for_request()
    cycle_id = request.args.get("cycle", type=int)
    mode = (request.args.get("mode") or "").strip()
    game_slug = request.args.get("game") or ""
    week = request.args.get("week", type=int)
    dart_tracking = bool(current_user.dart_sets_enabled)
    dart_set = (request.args.get("dart_set") or "").strip() if dart_tracking else ""

    query = PlaySession.query.filter_by(user_id=current_user.id)
    selected_cycle = None
    if cycle_id:
        selected_cycle = db.session.get(ChallengeCycle, cycle_id)
        if selected_cycle is None or selected_cycle.user_id != current_user.id:
            abort(404)
        query = query.filter_by(cycle_id=cycle_id)
    if mode in {"challenge", "bonus"}:
        query = query.filter_by(mode=mode)
    if game_slug in GAME_BY_SLUG:
        query = query.filter_by(game_slug=game_slug)
    if week and 1 <= week <= WEEKS:
        query = query.filter_by(week_index=week)
    if dart_set == "__none__":
        query = query.filter(
            db.or_(
                PlaySession.dart_set_name == "",
                PlaySession.dart_set_name.is_(None),
            )
        )
    elif dart_set:
        query = query.filter(PlaySession.dart_set_name == dart_set)

    total = query.count()
    per_page = current_app.config["MAX_SESSIONS_PER_PAGE"]
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = min(request.args.get("page", type=int) or 1, total_pages)
    if page < 1:
        page = 1
    sessions = (
        query.order_by(PlaySession.played_at.desc(), PlaySession.id.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )

    def history_page_url(target_page: int) -> str:
        args = request.args.to_dict()
        args["page"] = str(target_page)
        return url_for("main.history", **args)

    cycle_for_names = selected_cycle or active
    week_options = [
        (w, game_for_cycle_week(cycle_for_names, w).name) for w in range(1, WEEKS + 1)
    ]
    snapshot = build_snapshot(current_user, active)
    dart_options = (
        dart_set_options(snapshot["sessions"], current_user.dart_sets)
        if dart_tracking
        else []
    )
    return render_template(
        "history.html",
        sessions=sessions,
        selected_game=game_slug,
        selected_week=week,
        selected_mode=mode,
        selected_cycle=selected_cycle,
        selected_dart_set=dart_set,
        dart_tracking=dart_tracking,
        dart_options=dart_options,
        cycles=snapshot["cycles"],
        cycle_options=cycle_choices(snapshot),
        week_options=week_options,
        total=total,
        page=page,
        total_pages=total_pages,
        per_page=per_page,
        history_page_url=history_page_url,
        showing_start=(page - 1) * per_page + 1 if sessions else 0,
        showing_end=(page - 1) * per_page + len(sessions),
    )


@bp.post("/session/<int:session_id>/delete")
@login_required
def delete_session(session_id: int):
    session = db.session.get(PlaySession, session_id) or abort(404)
    if session.user_id != current_user.id:
        abort(404)
    mode = session.mode
    week = session.week_index
    cycle_id = session.cycle_id
    db.session.delete(session)
    db.session.commit()
    flash("Attempt deleted.", "info")
    if mode == "challenge" and week:
        return redirect(url_for("main.week", week=week, cycle=cycle_id))
    return redirect(url_for("main.games"))


@bp.get("/progress")
@login_required
def progress():
    selected = _select_cycle(request.args.get("cycle", type=int))
    scope = (request.args.get("scope") or "all").strip()
    if scope not in {"all", "cycle"}:
        scope = "all"

    dart_tracking = bool(current_user.dart_sets_enabled)
    dart_set = (request.args.get("dart_set") or "").strip() if dart_tracking else ""
    all_sessions = load_sessions(current_user.id)
    filtered_sessions = (
        [s for s in all_sessions if not s.dart_set_name]
        if dart_set == "__none__"
        else filter_by_dart_set(all_sessions, dart_set)
        if dart_set
        else all_sessions
    )
    snapshot = build_snapshot(current_user, selected, sessions=filtered_sessions)
    dart_options = (
        dart_set_options(all_sessions, current_user.dart_sets)
        if dart_tracking
        else []
    )
    breakdown_source = (
        all_sessions
        if scope == "all"
        else [s for s in all_sessions if s.cycle_id == selected.id]
    )
    dart_breakdown = (
        dart_set_breakdown(breakdown_source) if dart_tracking else []
    )

    summary = snapshot["summary"]
    cycle_sessions = summary["sessions"] if summary else []
    cycle_games = [
        game_stats(game, cycle_sessions) for game in GAMES
    ] if summary else []

    challenge_entries = snapshot["games"] if scope == "all" else cycle_games
    chart_entries = []
    for entry in challenge_entries:
        game = entry["game"]
        chart_entries.append(
            {
                "game": game,
                "stats": entry,
                "chart": line_chart(
                    entry["series"],
                    game.max_points,
                    lower_is_better=game.lower_is_better,
                    min_value=None if game.scoring == "bobs27" else 0,
                ),
            }
        )

    bonus_entries = []
    for entry in snapshot["bonus_games"]:
        game = entry["game"]
        if game.variants:
            for variant in game.variants:
                stats = entry["variant_stats"][variant.key]
                bonus_entries.append(
                    {
                        "game": game,
                        "variant": variant,
                        "stats": stats,
                        "chart": line_chart(
                            stats["series"],
                            game.max_points,
                            lower_is_better=game.lower_is_better,
                            min_value=None,
                        ),
                    }
                )
        else:
            bonus_entries.append(
                {
                    "game": game,
                    "variant": None,
                    "stats": entry,
                    "chart": line_chart(
                        entry["series"],
                        game.max_points,
                        lower_is_better=game.lower_is_better,
                        min_value=None,
                    ),
                }
            )

    all_time_bonus_rows = []
    for entry in snapshot["bonus_games"]:
        game = entry["game"]
        if game.variants:
            for variant in game.variants:
                all_time_bonus_rows.append(
                    {
                        "game": game,
                        "variant": variant,
                        "stats": entry["variant_stats"][variant.key],
                    }
                )
        else:
            all_time_bonus_rows.append(
                {"game": game, "variant": None, "stats": entry}
            )

    darts_thrown = (
        snapshot["cycle_darts_thrown"]
        if scope == "cycle"
        else snapshot["darts_thrown"]
    )
    return render_template(
        "progress.html",
        snapshot=snapshot,
        cycle=selected,
        cycle_options=cycle_choices(snapshot),
        scope=scope,
        chart_entries=chart_entries,
        bonus_entries=bonus_entries,
        cycle_games=cycle_games,
        all_time_bonus_rows=all_time_bonus_rows,
        darts_thrown=darts_thrown,
        dart_tracking=dart_tracking,
        dart_options=dart_options,
        selected_dart_set=dart_set,
        dart_breakdown=dart_breakdown,
    )


@bp.get("/about")
@login_required
def about():
    return render_template("about.html")


@bp.get("/healthz")
def healthz():
    return jsonify(status="ok")


@bp.get("/robots.txt")
def robots():
    return current_app.response_class(
        "User-agent: *\nDisallow: /\n", mimetype="text/plain"
    )


@bp.get("/favicon.ico")
def favicon():
    return redirect(url_for("static", filename="icons/icon.svg"))


@bp.get("/sw.js")
def service_worker():
    response = send_from_directory(
        current_app.static_folder, "sw.js", mimetype="application/javascript"
    )
    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache"
    return response


@bp.get("/manifest.webmanifest")
def manifest():
    theme = resolve_theme(current_user.theme) if current_user.is_authenticated else resolve_theme(None)
    data = {
        "name": "Power Darts Challenge",
        "short_name": "Power Darts",
        "description": (
            "A 24-week darts challenge: twelve routines, bonus games, and "
            "your own scores to beat."
        ),
        "id": "/",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "display_override": ["standalone", "browser"],
        "orientation": "any",
        "background_color": theme.background_color,
        "theme_color": theme.theme_color,
        "lang": "en-GB",
        "dir": "ltr",
        "categories": ["sports", "health", "lifestyle"],
        "icons": [
            {"src": "/static/icons/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"},
            {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/static/icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        "shortcuts": [
            {"name": "Current week", "short_name": "Challenge", "url": "/"},
            {"name": "The program", "short_name": "Program", "url": "/program"},
            {"name": "Progress", "short_name": "Progress", "url": "/progress"},
        ],
    }
    return Response(json.dumps(data), mimetype="application/manifest+json")
