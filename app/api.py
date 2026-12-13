"""JSON endpoints (score submission)."""

from __future__ import annotations

import json
from datetime import date

from flask import Blueprint, jsonify, request, url_for
from flask_login import current_user, login_required

from .cycles import (
    current_week,
    ensure_cycle,
    game_for_cycle_week,
    phase_locked_message,
    weekly_unlocked,
)
from .extensions import db
from .games import ALL_GAMES, GAME_BY_SLUG, Game, validate_attempt
from .models import DartSet, PlaySession

bp = Blueprint("api", __name__, url_prefix="/api")


def _integer(value, field: str) -> int:
    """Strict integer coercion for IDs; never truncate floats or accept bools."""
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a whole number")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        stripped = value.strip()
        if stripped and stripped.lstrip("+-").isdigit():
            return int(stripped)
    raise ValueError(f"{field} must be a whole number")


def _previous_best(user_id: int, game: Game, variant: str) -> PlaySession | None:
    query = PlaySession.query.filter(
        PlaySession.user_id == user_id,
        PlaySession.game_slug == game.slug,
        PlaySession.mode.in_(("challenge", "bonus")),
    )
    if game.has_variants:
        query = query.filter_by(variant=variant)
    ordering = (
        (PlaySession.points.asc(), PlaySession.secondary.asc(), PlaySession.id.asc())
        if game.lower_is_better
        else (
            PlaySession.points.desc(),
            PlaySession.secondary.desc(),
            PlaySession.id.asc(),
        )
    )
    return query.order_by(*ordering).first()


def _is_better(
    game: Game, points: int, secondary: int, previous: PlaySession | None
) -> bool:
    if previous is None:
        return True
    candidate = (points, secondary)
    incumbent = (previous.points, previous.secondary)
    return candidate < incumbent if game.lower_is_better else candidate > incumbent


@bp.post("/sessions")
@login_required
def save_session():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(ok=False, error="Expected a JSON body."), 400
    for field in ("mode", "game_slug", "variant"):
        if field in payload and payload[field] is not None and not isinstance(
            payload[field], str
        ):
            return jsonify(ok=False, error=f"{field} must be a string."), 400

    setup = payload.get("setup", {})
    if not isinstance(setup, dict):
        return jsonify(ok=False, error="setup must be an object."), 400
    if len(json.dumps(setup, separators=(",", ":"))) > 4096:
        return jsonify(ok=False, error="setup is too large."), 400

    cycle = ensure_cycle(current_user)
    # Persist a lazy rollover even if this save is rejected below.
    db.session.commit()
    today = date.today()

    session_id = payload.get("session_id")
    session = None
    if session_id:
        try:
            session_id = _integer(session_id, "session_id")
        except (TypeError, ValueError, OverflowError):
            return jsonify(ok=False, error="Invalid session id."), 400
        session = db.session.get(PlaySession, session_id)
        if session is None or session.user_id != current_user.id:
            return jsonify(ok=False, error="Session not found."), 404

    # Editing keeps the attempt's original mode/game/week; new attempts declare
    # them. Challenge play is weekly-only, so a new attempt must either name a
    # week or be a bonus game.
    if session is not None:
        mode = session.mode
        if mode not in {"challenge", "bonus"}:
            return (
                jsonify(ok=False, error="Casual play is no longer available."),
                400,
            )
        game = GAME_BY_SLUG.get(session.game_slug)
        week = session.week_index
        if game is None:
            return jsonify(ok=False, error="Unknown game."), 400
    else:
        raw_mode = (payload.get("mode") or "").strip().lower()
        week_raw = payload.get("week")
        game_slug = (payload.get("game_slug") or "").strip()
        game = GAME_BY_SLUG.get(game_slug)
        week = None

        if raw_mode in {"challenge", ""} and week_raw is not None:
            try:
                week = _integer(week_raw, "week")
            except (TypeError, ValueError, OverflowError):
                return jsonify(ok=False, error="A valid week is required."), 400
            if not 1 <= week <= 24:
                return jsonify(ok=False, error="Week must be between 1 and 24."), 400
            mode = "challenge"
            game = game_for_cycle_week(cycle, week)
        elif raw_mode == "challenge":
            return jsonify(ok=False, error="A challenge attempt needs a week."), 400
        elif raw_mode == "bonus" or (
            raw_mode == "" and game is not None and game.is_bonus
        ):
            if game is None:
                return jsonify(ok=False, error="Unknown game."), 400
            if not game.is_bonus:
                return (
                    jsonify(ok=False, error="That game is not a bonus game."),
                    400,
                )
            mode = "bonus"
        else:
            return (
                jsonify(
                    ok=False,
                    error="Choose a challenge week or a bonus game.",
                ),
                400,
            )

        if mode == "challenge":
            phase_message = phase_locked_message(cycle, week, today)
            if phase_message:
                return (
                    jsonify(
                        ok=False,
                        error=phase_message,
                        current_week=current_week(cycle, today),
                    ),
                    403,
                )
            if week != current_week(cycle, today) and not weekly_unlocked(
                current_user, cycle, today
            ):
                return (
                    jsonify(
                        ok=False,
                        error=(
                            "Play this week's challenge first to unlock the rest "
                            "of today."
                        ),
                        current_week=current_week(cycle, today),
                    ),
                    403,
                )

    variant = (payload.get("variant") or (game.default_variant if game else "")).strip()
    visits = payload.get("visits")
    if not isinstance(visits, list) or not visits:
        return jsonify(ok=False, error="A completed attempt is required."), 400

    try:
        normalized, score = validate_attempt(game, visits, variant)
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400

    # For edits, include the row's own old score: replacing the only attempt
    # with a worse score is not a new PB. New attempts have no row yet.
    previous = _previous_best(current_user.id, game, variant)
    previous_points = previous.points if previous else None
    previous_secondary = previous.secondary if previous else None
    is_pb = _is_better(game, score.points, score.secondary, previous)

    dart_set = None
    missing = object()
    raw_dart_set = payload.get("dart_set_id", missing)
    preserve_dart_set = session is not None and (
        raw_dart_set is missing or raw_dart_set == "preserve"
    )
    if raw_dart_set == "preserve" and session is None:
        return jsonify(ok=False, error="Nothing to preserve on a new attempt."), 400
    if not preserve_dart_set and raw_dart_set not in (None, "", missing):
        if not current_user.dart_sets_enabled:
            return jsonify(ok=False, error="Dart set tracking is off."), 400
        try:
            dart_set_id = _integer(raw_dart_set, "dart_set_id")
        except (TypeError, ValueError, OverflowError):
            return jsonify(ok=False, error="Invalid dart set."), 400
        dart_set = db.session.get(DartSet, dart_set_id)
        if dart_set is None or dart_set.user_id != current_user.id:
            return jsonify(ok=False, error="Dart set not found."), 400
    elif raw_dart_set is missing and session is None and current_user.dart_sets_enabled:
        dart_set = next(
            (item for item in current_user.dart_sets if item.is_default),
            current_user.dart_sets[0] if current_user.dart_sets else None,
        )

    if session is None:
        session = PlaySession(user_id=current_user.id, played_at=today)
        db.session.add(session)
        session.cycle_id = cycle.id if mode == "challenge" else None
    elif "played_at" in payload:
        # played_at drives the daily gate and streaks, so it is immutable. The
        # score pad already preserves the original date during ordinary edits.
        return jsonify(ok=False, error="An attempt's date cannot be changed."), 400

    session.week_index = week if mode == "challenge" else None
    session.game_slug = game.slug
    session.mode = mode
    session.variant = variant
    session.points = score.points
    session.secondary = score.secondary
    session.metrics = dict(score.metrics)
    session.setup = setup
    session.ended_reason = score.ended_reason
    session.rules_version = "1"
    session.visits = normalized
    if not preserve_dart_set:
        if dart_set is not None:
            session.dart_set_id = dart_set.id
            session.dart_set_name = dart_set.name
        else:
            # An explicit null clears the set; an omitted field during editing
            # preserves it, including a deleted set's historical name.
            session.dart_set_id = None
            session.dart_set_name = ""

    db.session.commit()

    if mode == "challenge":
        redirect = url_for("main.week", week=week, cycle=session.cycle_id)
    else:
        redirect = url_for("main.games")

    return jsonify(
        ok=True,
        session={
            "id": session.id,
            "week": session.week_index,
            "game": session.game_slug,
            "game_name": game.name,
            "mode": session.mode,
            "variant": session.variant,
            "dart_set": session.dart_set_name,
            "points": session.points,
            "secondary": session.secondary,
            "played_at": session.played_at.isoformat(),
            "ended_reason": session.ended_reason,
        },
        pb={
            "is_pb": is_pb,
            "previous": previous_points,
            "previous_secondary": previous_secondary,
            "points": score.points,
            "first": previous is None,
            "variant": variant,
            "max": game.max_points,
        },
        redirect=redirect,
    )
