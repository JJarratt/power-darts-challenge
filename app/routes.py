"""Page routes."""

from __future__ import annotations

import json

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
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .charts import line_chart
from .cycles import (
    challenge_week_states,
    ensure_cycle,
    game_for_cycle_week,
    resume_missed,
    skip_missed,
)
from .extensions import db
from .games import BONUS_GAMES, GAME_BY_SLUG, GAMES, WEEKS, Game
from .models import ChallengeCycle, PlaySession, user_today
from .outchart import chart as outchart_data
from .outchart import (
    QUICK_SELECT_DOUBLES,
    apply_quick_select,
    clear_quick_select,
    next_index,
    resolve_route,
    token_kind,
    token_label,
)
from .stats import (
    AttemptFact,
    CycleRef,
    bobs27_checkout_stats,
    build_snapshot,
    cricket_mpr_stats,
    cycle_choices,
    dart_set_breakdown,
    dart_set_options,
    double_trouble_target_stats,
    filter_by_dart_set,
    game_stats,
    load_sessions,
    special_visit_stats,
    week_summary,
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


def _resolve_cycle(
    cycle_id: int | None = None,
) -> tuple[ChallengeCycle, ChallengeCycle]:
    """Return ``(selected, active)`` cycles, ensuring the active one once."""
    active = _cycle_for_request()
    if not cycle_id:
        return active, active
    cycle = db.session.get(ChallengeCycle, cycle_id)
    if cycle is None or cycle.user_id != current_user.id:
        abort(404)
    return cycle, active


def _select_cycle(cycle_id: int | None = None) -> ChallengeCycle:
    return _resolve_cycle(cycle_id)[0]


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


def _chart_entry(
    game: Game,
    stats: dict,
    *,
    variant: object = None,
    min_value: int | None = None,
) -> dict:
    return {
        "game": game,
        "variant": variant,
        "stats": stats,
        "chart": line_chart(stats["series"], game.max_points, min_value=min_value),
    }


def _dart_set_context() -> dict:
    """Sets, feature flag and preselection for the score pad."""
    sets = sorted(
        current_user.dart_sets,
        key=lambda item: (not item.is_default, item.name.lower()),
    )
    selected = next((item for item in sets if item.is_default), None)
    if selected is None and sets:
        selected = sets[0]
    return {
        "dart_sets": sets,
        "dart_sets_enabled": bool(current_user.dart_sets_enabled and sets),
        "selected_dart_set_id": selected.id if selected else None,
    }


@bp.get("/")
@login_required
def home():
    cycle = _cycle_for_request()
    snapshot = build_snapshot(current_user, cycle, include_comparison=False)
    active = snapshot["active"]
    game_stats_entry = _game_entry(snapshot, active["game"])
    week_states = challenge_week_states(current_user, cycle, snapshot["today"])
    current_state = week_states[active["week"]]
    gate = {
        "week": active["week"],
        "game": active["game"],
        "unlocked": current_state["unlocked"],
        "week_start": active["start_date"],
        "week_end": active["end_date"],
    }
    missed = [week for week, state in week_states.items() if state["missed"]]
    gap = None
    if missed:
        gap = {
            "weeks": missed,
            "first": missed[0],
            "last": missed[-1],
            "start_date": cycle.week_start(missed[0]),
            "end_date": cycle.week_end(missed[-1]),
        }
    return render_template(
        "home.html",
        snapshot=snapshot,
        active=active,
        game_stats=game_stats_entry,
        gate=gate,
        gap=gap,
        next_up=snapshot["next_up"],
        week_states=week_states,
    )


@bp.post("/challenge/gap/skip")
@login_required
def skip_missed_weeks():
    cycle = _cycle_for_request()
    today = user_today(current_user)
    weeks = skip_missed(cycle, today)
    db.session.commit()
    if weeks:
        flash(
            "Skipped week" + ("s " if len(weeks) > 1 else " ") + _week_list(weeks) + ".",
            "info",
        )
    else:
        flash("There are no missed weeks to skip.", "info")
    return redirect(url_for("main.home"))


@bp.post("/challenge/gap/resume")
@login_required
def resume_missed_weeks():
    cycle = _cycle_for_request()
    today = user_today(current_user)
    first = resume_missed(cycle, today)
    db.session.commit()
    if first is None:
        flash("There are no missed weeks to resume.", "info")
    else:
        flash(f"Resumed the challenge at Week {first}.", "success")
    return redirect(url_for("main.home"))


def _week_list(weeks: list[int]) -> str:
    if len(weeks) == 1:
        return f"{weeks[0]}"
    if weeks == list(range(weeks[0], weeks[-1] + 1)):
        return f"{weeks[0]}–{weeks[-1]}"
    return ", ".join(str(week) for week in weeks)


@bp.get("/week/<int:week>")
@login_required
def week(week: int):
    if not 1 <= week <= WEEKS:
        abort(404)
    selected, active_cycle = _resolve_cycle(request.args.get("cycle", type=int))
    facts = load_sessions(
        current_user.id, cycle_id=selected.id, week_index=week
    )
    summary = week_summary(selected, week, facts)
    game = summary["game"]
    game_stats_entry = game_stats(
        game, load_sessions(current_user.id, game_slug=game.slug)
    )
    target_stats = double_trouble_target_stats(current_user.id, game)
    visit_stats = special_visit_stats(current_user.id, game)
    is_active = selected.id == active_cycle.id
    today = user_today(current_user)
    snapshot = {"cycle": selected}
    state = (
        challenge_week_states(current_user, active_cycle, today)[week]
        if is_active
        else {
            "locked": False,
            "phase_locked": False,
            "phase_message": None,
            "skipped": False,
            "missed": False,
        }
    )
    return render_template(
        "week.html",
        snapshot=snapshot,
        summary=summary,
        game=game,
        game_stats=game_stats_entry,
        target_stats=target_stats,
        visit_stats=visit_stats,
        cycle=selected,
        is_active_cycle=is_active,
        locked=state["locked"],
        phase_locked=state["phase_locked"],
        phase_message=state["phase_message"],
        skipped=state["skipped"],
        missed=state["missed"],
        prev_week=week - 1 if week > 1 else None,
        next_week=week + 1 if week < WEEKS else None,
    )


@bp.get("/play/<int:week>")
@login_required
def play(week: int):
    if not 1 <= week <= WEEKS:
        abort(404)
    cycle = _cycle_for_request()
    today = user_today(current_user)
    summary = week_summary(
        cycle,
        week,
        load_sessions(
            current_user.id, cycle_id=cycle.id, week_index=week
        ),
    )
    game = summary["game"]

    state = challenge_week_states(current_user, cycle, today)[week]
    if state["skipped"]:
        flash("That week was skipped.", "info")
        return redirect(url_for("main.week", week=week, cycle=cycle.id))
    if state["missed"]:
        flash("Choose Skip or Resume for your missed weeks first.", "info")
        return redirect(url_for("main.home"))
    if state["phase_locked"]:
        flash(state["phase_message"], "info")
        return redirect(url_for("main.week", week=week, cycle=cycle.id))
    if state["gate_locked"]:
        flash(state["gate_message"], "info")
        return redirect(url_for("main.week", week=week, cycle=cycle.id))

    game_stats_entry = game_stats(
        game, load_sessions(current_user.id, game_slug=game.slug)
    )
    return render_template(
        "play.html",
        mode="challenge",
        week=week,
        cycle=cycle,
        summary=summary,
        snapshot={"cycle": cycle},
        game=game,
        game_stats=game_stats_entry,
        config=game.config(),
        back_url=url_for("main.week", week=week, cycle=cycle.id),
        initial_variant=game.default_variant,
        pb_by_variant=_pb_by_variant(game_stats_entry),
        **_dart_set_context(),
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

    requested_variant = request.args.get("variant") or game.default_variant
    valid_variants = {item.key for item in game.variants}
    initial_variant = (
        requested_variant
        if requested_variant in valid_variants
        else game.default_variant
    )

    game_stats_entry = game_stats(
        game, load_sessions(current_user.id, game_slug=game.slug)
    )
    if game.slug == "bobs-27":
        summary = bobs27_checkout_stats(current_user.id, game)
        game_stats_entry["checkout"] = {
            "pct": summary["pct"],
            "hits": summary["hits"],
            "opportunities": summary["opportunities"],
        }
        game_stats_entry["checkout_variants"] = summary["variant_pcts"]
    elif game.slug == "cricket-count-up":
        summary = cricket_mpr_stats(current_user.id, game)
        game_stats_entry["mpr"] = {
            "mpr": summary["mpr"],
            "marks": summary["marks"],
            "rounds": summary["rounds"],
        }
    return render_template(
        "play.html",
        mode="bonus",
        week=None,
        cycle=cycle,
        summary=None,
        snapshot={"cycle": cycle},
        game=game,
        game_stats=game_stats_entry,
        config=game.config(),
        back_url=url_for("main.games"),
        initial_variant=initial_variant,
        pb_by_variant=_pb_by_variant(game_stats_entry),
        **_dart_set_context(),
    )


@bp.get("/outchart")
@login_required
def outchart():
    data = outchart_data()
    preferences = current_user.outchart_routes or {}
    bands = []
    for band in data.bands:
        rows = []
        for entry in band.entries:
            if entry.bogey:
                continue
            stored = preferences.get(str(entry.score))
            routes = entry.routes
            route = resolve_route(entry, stored)
            index = 0
            if isinstance(stored, int) and not isinstance(stored, bool) and 0 <= stored < len(routes):
                index = stored
            rows.append(
                {
                    "entry": entry,
                    "index": index,
                    "route": route,
                    "custom": index != 0,
                    "tappable": len(routes) > 1,
                }
            )
        bands.append({"label": band.label, "anchor": band.label, "rows": rows})
    return render_template(
        "outchart.html",
        bands=bands,
        token_kind=token_kind,
        token_label=token_label,
    )


def _outchart_error(message: str, status: int):
    if "application/json" in request.headers.get("Accept", ""):
        return jsonify(ok=False, error=message), status
    abort(status)


@bp.post("/outchart/<int:score>/cycle")
@login_required
def cycle_outchart(score: int):
    entry = outchart_data().entries.get(score)
    if entry is None or entry.bogey or len(entry.routes) <= 1:
        return _outchart_error("No alternative route for that score.", 404)

    preferences = dict(current_user.outchart_routes or {})
    clear_quick_select(preferences)
    new_index = next_index(entry, preferences.get(str(score)))
    if new_index == 0:
        preferences.pop(str(score), None)
    else:
        preferences[str(score)] = new_index
    current_user.outchart_routes = preferences
    db.session.commit()

    route = resolve_route(entry, new_index)
    payload = {
        "ok": True,
        "score": score,
        "index": new_index,
        "route": list(route),
        "custom": new_index != 0,
    }
    if "application/json" in request.headers.get("Accept", ""):
        return jsonify(payload)
    return redirect(url_for("main.outchart") + f"#out-{score}")


@bp.post("/outchart/quick-select")
@login_required
def quick_select_outchart():
    preferences = dict(current_user.outchart_routes or {})
    double = (request.form.get("double") or "").strip()
    if double in QUICK_SELECT_DOUBLES:
        preferences = apply_quick_select(preferences, outchart_data(), double)
        flash(f"Quick Select {double}: routes ending on {double} selected.", "success")
    else:
        clear_quick_select(preferences)
        flash("Quick Select off. Your current route choices are kept.", "info")
    current_user.outchart_routes = preferences
    db.session.commit()
    return redirect(url_for("auth.change_password") + "#outchart")


@bp.post("/outchart/clear-preferences")
@login_required
def clear_outchart_preferences():
    current_user.outchart_routes = {}
    db.session.commit()
    flash("All preferred outchart routes cleared. Defaults restored.", "success")
    return redirect(url_for("auth.change_password") + "#outchart")


@bp.get("/games")
@login_required
def games():
    cycle = _cycle_for_request()
    bonus_facts = load_sessions(current_user.id, mode="bonus")
    bonus_games = [
        game_stats(game, bonus_facts) for game in BONUS_GAMES
    ]
    for entry in bonus_games:
        if entry["game"].slug == "bobs-27":
            summary = bobs27_checkout_stats(current_user.id, entry["game"])
            entry["checkout"] = {
                "pct": summary["pct"],
                "hits": summary["hits"],
                "opportunities": summary["opportunities"],
            }
            entry["checkout_variants"] = summary["variant_pcts"]
        elif entry["game"].slug == "cricket-count-up":
            summary = cricket_mpr_stats(current_user.id, entry["game"])
            entry["mpr"] = {
                "mpr": summary["mpr"],
                "marks": summary["marks"],
                "rounds": summary["rounds"],
            }
    return render_template(
        "games.html",
        snapshot={"cycle": cycle},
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
    selected, active_cycle = _resolve_cycle(request.args.get("cycle", type=int))
    snapshot = build_snapshot(current_user, selected)
    week_states = (
        challenge_week_states(current_user, selected, snapshot["today"])
        if selected.id == active_cycle.id
        else {}
    )
    return render_template(
        "program.html",
        snapshot=snapshot,
        cycle=selected,
        cycle_options=cycle_choices(snapshot),
        week_states=week_states,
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

    query = (
        db.session.query(
            PlaySession.id,
            PlaySession.game_slug,
            PlaySession.mode,
            PlaySession.variant,
            PlaySession.cycle_id,
            ChallengeCycle.number,
            PlaySession.week_index,
            PlaySession.played_at,
            PlaySession.points,
            PlaySession.secondary,
            PlaySession.dart_set_name,
            PlaySession.darts_thrown,
        )
        .outerjoin(ChallengeCycle, PlaySession.cycle_id == ChallengeCycle.id)
        .filter(PlaySession.user_id == current_user.id)
    )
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
    rows = (
        query.order_by(PlaySession.played_at.desc(), PlaySession.id.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    sessions = [
        AttemptFact(
            id=row[0],
            game_slug=row[1],
            mode=row[2],
            variant=row[3] or "",
            cycle_id=row[4],
            week_index=row[6],
            played_at=row[7],
            points=row[8],
            secondary=row[9],
            dart_set_name=row[10] or "",
            darts_thrown=row[11] or 0,
            cycle=CycleRef(row[5]) if row[5] is not None else None,
        )
        for row in rows
    ]

    def history_page_url(target_page: int) -> str:
        args = request.args.to_dict()
        args["page"] = str(target_page)
        return url_for("main.history", **args)

    cycle_for_names = selected_cycle or active
    week_options = [
        (w, game_for_cycle_week(cycle_for_names, w).name) for w in range(1, WEEKS + 1)
    ]
    played_cycle_ids = {
        row[0]
        for row in db.session.query(PlaySession.cycle_id)
        .filter(
            PlaySession.user_id == current_user.id,
            PlaySession.mode == "challenge",
            PlaySession.cycle_id.is_not(None),
        )
        .distinct()
    }
    cycle_options = [
        {"cycle": cycle}
        for cycle in sorted(current_user.cycles, key=lambda c: (c.start_date, c.number))
        if cycle.id in played_cycle_ids or cycle.id == active.id
    ]
    if dart_tracking:
        dart_names = {
            row[0]
            for row in db.session.query(PlaySession.dart_set_name)
            .filter_by(user_id=current_user.id)
            .distinct()
            if row[0]
        }
        dart_names.update(item.name for item in current_user.dart_sets)
        dart_options = sorted(dart_names, key=str.lower)
    else:
        dart_options = []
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
        cycle_options=cycle_options,
        week_options=week_options,
        total=total,
        page=page,
        total_pages=total_pages,
        history_page_url=history_page_url,
        showing_start=(page - 1) * per_page + 1 if sessions else 0,
        showing_end=(page - 1) * per_page + len(sessions),
    )


@bp.post("/session/<int:session_id>/delete")
@login_required
def delete_session(session_id: int):
    row = (
        db.session.query(
            PlaySession.mode, PlaySession.week_index, PlaySession.cycle_id
        )
        .filter_by(id=session_id, user_id=current_user.id)
        .first()
    )
    if row is None:
        abort(404)
    mode, week, cycle_id = row
    db.session.query(PlaySession).filter_by(
        id=session_id, user_id=current_user.id
    ).delete(synchronize_session=False)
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
    snapshot = build_snapshot(
        current_user, selected, sessions=filtered_sessions, include_series=True
    )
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
    chart_entries = [
        _chart_entry(
            entry["game"],
            entry,
            min_value=None if entry["game"].scoring == "bobs27" else 0,
        )
        for entry in challenge_entries
    ]

    bonus_entries = []
    for entry in snapshot["bonus_games"]:
        game = entry["game"]
        if game.variants:
            for variant in game.variants:
                bonus_entries.append(
                    _chart_entry(
                        game,
                        entry["variant_stats"][variant.key],
                        variant=variant,
                    )
                )
        else:
            bonus_entries.append(_chart_entry(game, entry))

    all_time_rows = [
        {
            "badge": entry["game"].order,
            "game": entry["game"],
            "variant": None,
            "stats": entry,
        }
        for entry in snapshot["games"]
    ] + [
        {
            "badge": "★",
            "game": row["game"],
            "variant": row["variant"],
            "stats": row["stats"],
        }
        for row in bonus_entries
    ]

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
        all_time_rows=all_time_rows,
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
    try:
        db.session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return jsonify(status="error"), 503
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
