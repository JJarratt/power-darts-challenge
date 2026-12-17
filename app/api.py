"""JSON endpoints (score submission).

The score pad posts one completed attempt here. The server is authoritative:
it resolves the game/week server-side, applies the shared week-lock rules,
normalises and rescores visits, records PB metadata, and persists the attempt.
Responses use ``{ok, error}`` on failures so the JS client can show a message
without relying on HTML error pages. Attempts are immutable once saved.
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request, url_for
from flask_login import current_user, login_required

from .cycles import (
    challenge_week_states,
    current_week,
    ensure_cycle,
    game_for_cycle_week,
    skip_missed,
)
from .extensions import db
from .games import GAME_BY_SLUG, Game, validate_attempt
from .models import DartSet, PlaySession, user_today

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
    """Find the current PB attempt before inserting a new one.

    Only challenge and bonus attempts count (not other/legacy modes). Variant
    games compare within the same variant; variant-less games compare across
    their rows. Ordering mirrors stats._best: points, secondary, earliest row.
    """
    query = PlaySession.query.filter(
        PlaySession.user_id == user_id,
        PlaySession.game_slug == game.slug,
        PlaySession.mode.in_(("challenge", "bonus")),
    )
    if game.has_variants:
        query = query.filter_by(variant=variant)
    return query.order_by(
        PlaySession.points.desc(),
        PlaySession.secondary.desc(),
        PlaySession.id.asc(),
    ).first()


def _is_better(points: int, secondary: int, previous: PlaySession | None) -> bool:
    """First attempt is always a PB; later attempts must strictly improve.

    ``points`` ranks first and ``secondary`` breaks ties. Equal scores are not
    reported as a new PB (the earlier attempt already holds it).
    """
    if previous is None:
        return True
    candidate = (points, secondary)
    incumbent = (previous.points, previous.secondary)
    return candidate > incumbent


@bp.post("/sessions")
@login_required
def save_session():
    """Validate, score and store one completed score-pad attempt."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(ok=False, error="Expected a JSON body."), 400
    for field in ("mode", "game_slug", "variant"):
        if field in payload and payload[field] is not None and not isinstance(
            payload[field], str
        ):
            return jsonify(ok=False, error=f"{field} must be a string."), 400

    cycle = ensure_cycle(current_user)
    # Persist a lazy rollover even if this save is rejected below so calendar
    # progress made during a valid session is not lost on a 400/403 response.
    db.session.commit()
    today = user_today(current_user)

    if payload.get("session_id") not in (None, ""):
        # Attempts are immutable once saved. Mistakes are corrected with the
        # pad's Undo/Reset before saving; delete and re-enter a whole attempt if
        # it was committed by mistake.
        return (
            jsonify(
                ok=False,
                error="Saved attempts cannot be edited; start a new attempt.",
            ),
            400,
        )

    raw_mode = (payload.get("mode") or "").strip().lower()
    week_raw = payload.get("week")
    game_slug = (payload.get("game_slug") or "").strip()
    game = GAME_BY_SLUG.get(game_slug)
    week = None

    # Resolve the authoritative mode/game. A challenge payload's game is
    # derived from the cycle's snapshotted week mapping (never trusted from the
    # client), while bonus payloads must name a known bonus game. Empty mode is
    # accepted for backward compatibility with older score-pad clients.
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

    # Enforce the shared week-lock policy. Order is significant for the user:
    # phase availability first, then explicitly skipped/missed weeks, then
    # today's same-phase weekly gate. Each branch returns 403 with the current
    # week so the client can redirect to the right page.
    if mode == "challenge":
        state = challenge_week_states(current_user, cycle, today)[week]
        current = current_week(cycle, today)
        if state["phase_locked"]:
            return (
                jsonify(
                    ok=False,
                    error=state["phase_message"],
                    current_week=current,
                ),
                403,
            )
        if state["skipped"]:
            return (
                jsonify(
                    ok=False,
                    error="That week was skipped.",
                    current_week=current,
                ),
                403,
            )
        if state["missed"]:
            return (
                jsonify(
                    ok=False,
                    error="Choose Skip or Resume for your missed weeks first.",
                    current_week=current,
                ),
                403,
            )
        if state["gate_locked"]:
            return (
                jsonify(
                    ok=False,
                    error=state["gate_message"],
                    current_week=current,
                ),
                403,
            )

    variant = (payload.get("variant") or (game.default_variant if game else "")).strip()
    visits = payload.get("visits")
    if not isinstance(visits, list) or not visits:
        return jsonify(ok=False, error="A completed attempt is required."), 400

    # Normalises JSON inputs and computes the official score; any game rule or
    # shape violation becomes a 400 with the validator's message.
    try:
        normalized, score = validate_attempt(game, visits, variant)
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400

    # Saved attempts are immutable, so the previous best always comes from
    # earlier rows and this attempt is compared against it as a new PB.
    previous = _previous_best(current_user.id, game, variant)
    previous_points = previous.points if previous else None
    previous_secondary = previous.secondary if previous else None
    is_pb = _is_better(score.points, score.secondary, previous)

    # Dart-set selection semantics:
    # * field present with an ID -> use that owned set (tracking must be on);
    # * field present but null/"" -> explicitly "No set" (even when tracking on);
    # * field absent -> fall back to the player's default/first set if tracking
    #   is enabled, otherwise no set.
    dart_set = None
    if "dart_set_id" in payload:
        raw_dart_set = payload.get("dart_set_id")
        if raw_dart_set not in (None, ""):
            if not current_user.dart_sets_enabled:
                return jsonify(ok=False, error="Dart set tracking is off."), 400
            try:
                dart_set_id = _integer(raw_dart_set, "dart_set_id")
            except (TypeError, ValueError, OverflowError):
                return jsonify(ok=False, error="Invalid dart set."), 400
            dart_set = db.session.get(DartSet, dart_set_id)
            if dart_set is None or dart_set.user_id != current_user.id:
                return jsonify(ok=False, error="Dart set not found."), 400
        # An explicit null/"" means "No set"; an omitted field uses the default.
    elif current_user.dart_sets_enabled:
        dart_set = next(
            (item for item in current_user.dart_sets if item.is_default),
            current_user.dart_sets[0] if current_user.dart_sets else None,
        )

    if mode == "challenge":
        # Saving a challenge attempt now means any completed missed weeks are
        # skipped permanently before this attempt is stored, so the new attempt
        # becomes the latest activity and earlier gaps cannot be resumed.
        skip_missed(cycle, today)
    # Build the immutable attempt row. Challenge attempts link to the active
    # cycle/week; bonus attempts leave both NULL. Only the first challenge save
    # stamps program_started_at, which freezes the lazy week-1 sliding.
    session = PlaySession(user_id=current_user.id, played_at=today)
    db.session.add(session)
    session.cycle_id = cycle.id if mode == "challenge" else None
    if mode == "challenge" and cycle.program_started_at is None:
        cycle.program_started_at = today

    session.week_index = week if mode == "challenge" else None
    session.game_slug = game.slug
    session.mode = mode
    session.variant = variant
    session.points = score.points
    session.secondary = score.secondary
    session.ended_reason = score.ended_reason
    session.visits = normalized
    # Denormalised count used by stats/streaks without parsing visit JSON.
    session.darts_thrown = game.darts_for_visits(normalized)
    if dart_set is not None:
        session.dart_set_id = dart_set.id
        session.dart_set_name = dart_set.name
    else:
        session.dart_set_id = None
        session.dart_set_name = ""

    db.session.commit()

    # The client redirects after showing the PB banner: challenge attempts go
    # back to their week page, bonus attempts to the games hub.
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
