"""Aggregations for the dashboard, program grid and progress charts.

The snapshot is built from lightweight attempt facts -- only the columns the
views display, never the stored dart lists -- so page cost stays flat as
history grows. Progress opts into per-attempt chart series explicitly.

Specialised statistics (checkout rates, target hit rates, visit patterns) are
derived helpers that read only the JSON columns they need via SQL projection:
add new specialised games here rather than loading full ``PlaySession`` rows or
parsing every attempt in a template. Trend/comparison data is computed in
Python from the already-loaded ``AttemptFact`` list so each request runs one
main query plus a small number of targeted aggregate queries.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func

from .cycles import current_week, game_for_cycle_week, weekly_unlocked
from .extensions import db
from .games import ALL_GAMES, GAMES, Game
from .models import ChallengeCycle, PlaySession, User, user_today

# Only Double Trouble records exact double attempts for a checkout summary.
CHECKOUT_GAME_SLUGS = frozenset({"double-trouble"})


@dataclass(frozen=True)
class CycleRef:
    """The only cycle detail an attempt row renders: its number.

    Keeping this tiny object (rather than a full ``ChallengeCycle`` ORM row)
    lets History/session-row templates show "Cycle 2" without lazy-loading
    relationships per row.
    """

    number: int


@dataclass(frozen=True)
class AttemptFact:
    """One attempt without its dart-by-dart JSON.

    This is the unit of work for all general stats/snapshots: plain immutable
    fields copied from the projected SQL row. ``played_at`` is the local
    calendar date stored on the attempt; ``cycle`` is only populated for
    challenge attempts linked to a cycle. ``week_index`` is ``None`` for bonus
    attempts and archived/legacy challenge rows may still carry it.
    """

    id: int
    game_slug: str
    mode: str
    variant: str
    cycle_id: int | None
    week_index: int | None
    played_at: date
    points: int
    secondary: int
    dart_set_name: str
    darts_thrown: int
    cycle: CycleRef | None = None


def load_sessions(
    user_id: int,
    *,
    mode: str | None = None,
    game_slug: str | None = None,
    cycle_id: int | None = None,
    week_index: int | None = None,
) -> list[AttemptFact]:
    """Every attempt that counts towards stats, as light facts.

    Optional filters let individual pages load only what they show. The query
    projects explicit columns (never ``PlaySession.*`` / ``visits``) and left
    joins cycles just for the display number, so the cost is proportional to
    the number of attempts represented by tiny tuples rather than JSON blobs.
    Rows are ordered chronologically by ``(played_at, id)``; callers that need
    newest-first re-sort. ``darts_thrown`` is coalesced for legacy NULL rows.
    """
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
            func.coalesce(PlaySession.darts_thrown, 0),
        )
        .outerjoin(ChallengeCycle, PlaySession.cycle_id == ChallengeCycle.id)
        .filter(PlaySession.user_id == user_id)
    )
    if mode is not None:
        query = query.filter(PlaySession.mode == mode)
    if game_slug is not None:
        query = query.filter(PlaySession.game_slug == game_slug)
    if cycle_id is not None:
        query = query.filter(PlaySession.cycle_id == cycle_id)
    if week_index is not None:
        query = query.filter(PlaySession.week_index == week_index)
    rows = query.order_by(
        PlaySession.played_at.asc(), PlaySession.id.asc()
    ).all()
    return [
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


def filter_by_dart_set(
    sessions: list[AttemptFact], dart_set_name: str
) -> list[AttemptFact]:
    """Attempts recorded with a particular set name ('' means no set).

    Filtering happens in Python on the already-loaded facts because the set
    is stored as a snapshot name, not a live relationship; passing ``""``
    selects attempts made without tracking a dart set.
    """
    return [s for s in sessions if s.dart_set_name == dart_set_name]


def dart_set_options(
    sessions: list[AttemptFact], sets: list
) -> list[str]:
    """Every set name worth offering in a filter, alphabetically.

    Combines names found in historical attempts (including deleted sets, whose
    name snapshot remains) with the player's current sets, deduplicated and
    sorted case-insensitively.
    """
    names = {s.dart_set_name for s in sessions if s.dart_set_name}
    names.update(item.name for item in sets)
    return sorted(names, key=str.lower)


def dart_set_breakdown(sessions: list[AttemptFact]) -> list[dict]:
    """Attempts, darts and last use grouped by the recorded set name.

    The unnamed group (``name == ""``) is sorted after named sets via the
    ``row["name"] == ""`` key so "no set" does not jump to the top with an
    empty string. ``last_played`` is the latest attempt date in each group.
    """
    groups: dict[str, dict] = {}
    for session in sessions:
        name = session.dart_set_name
        row = groups.setdefault(
            name,
            {
                "name": name,
                "attempts": 0,
                "darts": 0,
                "last_played": None,
            },
        )
        row["attempts"] += 1
        row["darts"] += session.darts_thrown
        if row["last_played"] is None or session.played_at > row["last_played"]:
            row["last_played"] = session.played_at
    return sorted(
        groups.values(),
        key=lambda row: (row["name"] == "", row["name"].lower()),
    )


def _best(sessions: list[AttemptFact], game: Game) -> AttemptFact | None:
    """Highest-scoring attempt; ties break on secondary then earliest row.

    ``-id`` inside ``max`` means smaller IDs win exact points/secondary ties,
    matching the API's previous-best ordering so displayed PBs and PB flags
    agree. The ``game`` parameter is accepted for future game-specific
    tie-breakers and callsite symmetry.
    """
    if not sessions:
        return None
    return max(sessions, key=lambda s: (s.points, s.secondary, -s.id))


def _checkout_stats(game: Game, sessions: list[AttemptFact]) -> dict | None:
    """Summary checkout rate for games whose attempts record out hits.

    Only Double Trouble qualifies: its ``secondary`` is the number of doubles
    hit across visited targets, and each attempt contributes three darts per
    target to ``darts_thrown``. ``average`` is outs per attempt and ``pct`` is
    hits / opportunities rounded to a whole percent.
    """
    if game.slug not in CHECKOUT_GAME_SLUGS:
        return None
    attempts = len(sessions)
    hits = sum(session.secondary for session in sessions)
    opportunities = sum(session.darts_thrown for session in sessions)
    return {
        "attempts": attempts,
        "hits": hits,
        "opportunities": opportunities,
        "average": round(hits / attempts, 1) if attempts else 0.0,
        "pct": round(hits / opportunities * 100) if opportunities else 0,
    }


def double_trouble_target_stats(user_id: int, game: Game) -> dict | None:
    """All-time per-double hit rates for Double Trouble.

    The score pad stores one choice (0-3 hits) per target in ``visits``, so the
    target breakdown can be derived without a schema change.

    Only well-formed attempts (20 integer choices matching the 20 targets) are
    counted; booleans are excluded because ``bool`` subclasses ``int``. Each
    target has the same opportunity count (3 darts per attempt), so hit
    percentages share ``opportunities``. ``best`` groups up to three targets
    tied for the most hits (omitted if all zero); ``opportunity`` groups up to
    three targets tied for the fewest hits, used for the coaching callout in
    the week view. Returns ``None`` when no valid attempt exists.
    """
    if game.slug != "double-trouble":
        return None
    targets = tuple(game.visit_targets)
    sessions = (
        db.session.query(PlaySession.visits)
        .filter_by(user_id=user_id, game_slug=game.slug)
        .all()
    )
    attempts = 0
    hits = [0] * len(targets)
    # SQL projects only the visits column; each row is a 1-tuple here.
    for (visits,) in sessions:
        visits = visits or []
        if len(visits) != len(targets):
            continue
        attempts += 1
        for index, value in enumerate(visits):
            if isinstance(value, int) and not isinstance(value, bool):
                hits[index] += value
    if attempts == 0:
        return None

    opportunities = attempts * game.darts_per_visit
    rows = [
        {
            "target": target,
            "hits": hits[index],
            "opportunities": opportunities,
            "pct": round(hits[index] / opportunities * 100)
            if opportunities
            else 0,
        }
        for index, target in enumerate(targets)
    ]

    def group(indices: list[int]) -> dict:
        # Targets in a tie group share hits/pct, so the first row represents
        # the group's totals while ``targets`` lists every member name.
        return {
            "targets": [rows[index]["target"] for index in indices],
            "hits": rows[indices[0]]["hits"],
            "opportunities": opportunities,
            "pct": rows[indices[0]]["pct"],
        }

    best_hits = max(hits)
    highest = [index for index, value in enumerate(hits) if value == best_hits]
    best = group(highest) if best_hits > 0 and len(highest) <= 3 else None
    min_hits = min(hits)
    lowest = [index for index, value in enumerate(hits) if value == min_hits]
    opportunity = group(lowest) if len(lowest) <= 3 else None
    return {"best": best, "opportunity": opportunity, "attempts": attempts}


def bobs27_checkout_stats(user_id: int, game: Game) -> dict:
    """All-time checkout percentages for Bob's 27 by variant and combined.

    Hits are D1-D20 hits (bull rounds are excluded); opportunities are three
    darts for each double round actually played, so early Classic busts count
    only the rounds reached. ``visits`` has at most 21 entries: indices 0-19
    are D1-D20 choices (0-3 hits) and index 20 is the bull round, which is
    ignored for checkout percentage. Malformed/short rows contribute only the
    double rounds present; variant buckets fall back to the default variant
    for legacy/blank values. Percentages in ``variant_pcts`` and overall
    ``pct`` are rounded whole numbers.
    """
    sessions = (
        db.session.query(PlaySession.variant, PlaySession.visits)
        .filter_by(user_id=user_id, game_slug=game.slug)
        .all()
    )
    # Track every declared variant plus a combined row so the UI can show both
    # per-mode and overall checkout rates.
    variants = {
        variant.key: {"hits": 0, "opportunities": 0}
        for variant in game.variants
    }
    combined = {"hits": 0, "opportunities": 0}
    for variant, visits in sessions:
        visits = visits or []
        double_rounds = min(len(visits), 20)
        hits = sum(
            value
            for value in visits[:20]
            if isinstance(value, int) and not isinstance(value, bool)
        )
        opportunities = double_rounds * game.darts_per_visit
        combined["hits"] += hits
        combined["opportunities"] += opportunities
        bucket = variants.get(variant or game.default_variant)
        if bucket is not None:
            bucket["hits"] += hits
            bucket["opportunities"] += opportunities

    def pct(bucket: dict) -> int:
        return (
            round(bucket["hits"] / bucket["opportunities"] * 100)
            if bucket["opportunities"]
            else 0
        )

    return {
        "pct": pct(combined),
        "hits": combined["hits"],
        "opportunities": combined["opportunities"],
        "variant_pcts": {key: pct(bucket) for key, bucket in variants.items()},
    }


def special_visit_stats(user_id: int, game: Game) -> dict | None:
    """Derived visit stats for games 10-12 (171s, 180s, Bully miss rate).

    Switch Hitter and Trebles For Show share the bonus-dart bonus pattern:
    their ``bonus_dart_value`` (treble value 5) appears three times in a visit
    for a 171/180. Bully Bully instead reports the percentage of all darts
    that scored zero (miss rate) across list/tuple visit rows. Any malformed
    or legacy visit shapes are skipped rather than failing the page. Returns a
    small ``{label, value, suffix}`` dict consumed by the week template.
    """
    if game.slug not in {"switch-hitter", "trebles-for-show", "bully-bully"}:
        return None
    sessions = (
        db.session.query(PlaySession.visits)
        .filter_by(user_id=user_id, game_slug=game.slug)
        .all()
    )
    if game.slug == "bully-bully":
        misses = 0
        total = 0
        for (visits,) in sessions:
            for visit in visits or []:
                if not isinstance(visit, (list, tuple)):
                    continue
                total += len(visit)
                misses += sum(1 for value in visit if value == 0)
        pct = round(misses / total * 100) if total else 0
        return {"label": "Miss rate", "value": pct, "suffix": "%"}

    target = game.bonus_dart_value
    count = 0
    # A bonus visit is exactly three darts all equal to the game's bonus value;
    # len == 3 guards against legacy/malformed visit arrays of another size.
    for (visits,) in sessions:
        for visit in visits or []:
            if (
                isinstance(visit, (list, tuple))
                and len(visit) == 3
                and all(value == target for value in visit)
            ):
                count += 1
    label = "171s" if game.slug == "switch-hitter" else "180s"
    return {"label": label, "value": count, "suffix": ""}


def _game_summary(
    game: Game,
    sessions: list[AttemptFact],
    *,
    include_series: bool,
) -> dict:
    """Aggregate one game's attempt facts for progress/game cards.

    ``series`` is only populated when the caller requests chart data (Progress
    page); each tuple is ``(played_at, points, id)`` in chronological order so
    ``line_chart`` can plot it. Averages are rounded to one decimal. ``_best``
    uses the shared tie-break (points, secondary, earliest id).
    """
    ordered = sorted(sessions, key=lambda s: (s.played_at, s.id))
    best = _best(sessions, game)
    return {
        "attempts": len(sessions),
        "darts_thrown": sum(s.darts_thrown for s in sessions),
        "best": best,
        "best_points": best.points if best else 0,
        "best_secondary": best.secondary if best else 0,
        "average": round(sum(s.points for s in sessions) / len(sessions), 1)
        if sessions
        else 0,
        "average_secondary": round(
            sum(s.secondary for s in sessions) / len(sessions), 1
        )
        if sessions
        else 0.0,
        "last_played": ordered[-1].played_at if ordered else None,
        "series": [
            (s.played_at, s.points, s.id) for s in ordered
        ]
        if include_series
        else [],
    }


def game_stats(
    game: Game,
    sessions: list[AttemptFact],
    variant: str | None = None,
    *,
    include_series: bool = True,
) -> dict:
    """Stats for one game, optionally restricted to a variant.

    Always returns the game's shape: overall summary, optional checkout
    summary for supported games, and a ``variant_stats`` entry per declared
    variant (computed from the filtered ``gs`` list, so callers asking for a
    variant see empty stats for the other variants). The input facts are not
    mutated; filtering selects references from the provided list.
    """
    # Single pass selection of the game's attempts (and optionally one variant);
    # callers often pass all-time facts shared across every game card.
    gs = [
        s
        for s in sessions
        if s.game_slug == game.slug and (variant is None or s.variant == variant)
    ]
    summary = _game_summary(game, gs, include_series=include_series)
    stats = {
        "game": game,
        **summary,
        "checkout": _checkout_stats(game, gs),
        "variant": variant or "",
        "variant_stats": {},
    }
    for v in game.variants:
        v_sessions = [s for s in gs if s.variant == v.key]
        stats["variant_stats"][v.key] = {
            "variant": v,
            **_game_summary(game, v_sessions, include_series=include_series),
        }
    return stats


def week_summary(
    cycle: ChallengeCycle,
    week: int,
    sessions: list[AttemptFact],
    *,
    matching_sessions: list[AttemptFact] | None = None,
) -> dict:
    """Summarise one program week for the grid/week page.

    ``matching_sessions`` lets bulk callers pass an already-grouped bucket for
    this week; otherwise the supplied facts are filtered by ``week_index``.
    Sessions are ranked like ``_best`` (points, secondary, earliest id) so
    ``sessions[0]``/``best`` are the week's PB. Unplayed weeks still return the
    full shape with zeroed best fields and ``played=False``. Week boundaries
    come from the cycle's calendar, which may have been paused/resumed.
    """
    game = game_for_cycle_week(cycle, week)
    candidates = (
        [s for s in sessions if s.week_index == week]
        if matching_sessions is None
        else matching_sessions
    )
    week_sessions = sorted(
        candidates,
        key=lambda s: (s.points, s.secondary, -s.id),
        reverse=True,
    )
    best = week_sessions[0] if week_sessions else None
    return {
        "week": week,
        "game": game,
        "phase": 1 if week <= 12 else 2,
        "sessions": week_sessions,
        "attempts": len(week_sessions),
        "best": best,
        "best_points": best.points if best else 0,
        "best_secondary": best.secondary if best else 0,
        "played": bool(week_sessions),
        "last_played": max((s.played_at for s in week_sessions), default=None),
        "start_date": cycle.week_start(week),
        "end_date": cycle.week_end(week),
    }


def _program_score(weeks: list[dict]) -> int:
    """Cycle program score: sum of the best attempt in each of the 24 weeks."""
    return sum(w["best_points"] for w in weeks)


def _cycle_games(cycle: ChallengeCycle) -> list[Game]:
    """Unique games used by a cycle, in first-occurrence program order.

    A 24-week cycle repeats the 12-game sequence twice, so the "best per game"
    comparison total must count each distinct game once, not once per week.
    """
    seen: set[str] = set()
    games: list[Game] = []
    for week in range(1, 25):
        game = game_for_cycle_week(cycle, week)
        if game.slug not in seen:
            seen.add(game.slug)
            games.append(game)
    return games


def _cycle_summary(
    cycle: ChallengeCycle,
    sessions: list[AttemptFact],
    today: date,
    *,
    cycle_sessions: list[AttemptFact] | None = None,
) -> dict:
    """Summary dict for one cycle's challenge attempts.

    ``cycle_sessions`` is the optional pre-bucketed shortcut used by
    ``build_snapshot``; without it the passed facts are filtered by challenge
    mode and cycle ID. Weeks 1-24 are always emitted even when unplayed.
    ``program_score`` sums weekly bests, while ``game_best_total`` sums the
    best attempt for each distinct game in the cycle (for the head-to-head
    comparison tiles). ``program_max`` is derived from the cycle's snapshotted
    sequence, not the current global program, so old cycles keep their scale.
    Status uses the archived end date, or the scheduled Sunday for an active
    cycle.
    """
    challenge = (
        [s for s in sessions if s.mode == "challenge" and s.cycle_id == cycle.id]
        if cycle_sessions is None
        else [s for s in cycle_sessions if s.mode == "challenge"]
    )
    by_week: dict[int, list[AttemptFact]] = defaultdict(list)
    by_game: dict[str, list[AttemptFact]] = defaultdict(list)
    for session in challenge:
        # Challenge rows normally always carry week_index; legacy/bad rows with
        # None simply do not match any week bucket and are ignored by grid stats.
        by_week[session.week_index].append(session)
        by_game[session.game_slug].append(session)
    weeks = [
        week_summary(cycle, w, challenge, matching_sessions=by_week.get(w, []))
        for w in range(1, 25)
    ]
    program_score = _program_score(weeks)
    program_max = sum(
        game_for_cycle_week(cycle, w).max_points or 0 for w in range(1, 25)
    )
    best_total = 0
    for game in _cycle_games(cycle):
        gs = by_game.get(game.slug, [])
        best = _best(gs, game)
        best_total += best.points if best else 0
    # Active cycles have no end_date yet; use their scheduled Sunday for display
    # and status comparisons so the UI can label them current/complete.
    end = cycle.end_date or cycle.scheduled_end
    return {
        "cycle": cycle,
        "sessions": challenge,
        "attempts": len(challenge),
        "darts_thrown": sum(s.darts_thrown for s in challenge),
        "weeks": weeks,
        "weeks_played": sum(1 for w in weeks if w["played"]),
        "program_score": program_score,
        "program_pct": (program_score / program_max * 100) if program_max else 0,
        "program_max": program_max,
        "game_best_total": best_total,
        "status": "current"
        if cycle.start_date <= today <= end
        else ("complete" if end < today else "upcoming"),
    }


def _cycle_comparison(
    cycles: list[ChallengeCycle],
    sessions: list[AttemptFact],
    *,
    indexed_sessions: dict[tuple[int, str], list[AttemptFact]] | None = None,
) -> list[dict]:
    """Build the cycle-comparison matrix (rows=challenge games, cols=cycles).

    Only challenge attempts participate. ``indexed_sessions`` can be supplied
    by ``build_snapshot`` to reuse its one-pass bucket; otherwise this function
    builds the ``(cycle_id, game_slug) -> facts`` index itself. Each cell shows
    the cycle's PB for that game, and the row's ``best`` is the PB across all
    displayed cycles using the shared tie-break.
    """
    rows = []
    challenge = [s for s in sessions if s.mode == "challenge"]
    if indexed_sessions is None:
        indexed_sessions = defaultdict(list)
        for session in challenge:
            indexed_sessions[(session.cycle_id, session.game_slug)].append(session)
    for game in GAMES:
        cells = []
        cell_bests = []
        for cycle in cycles:
            cs = indexed_sessions.get((cycle.id, game.slug), [])
            best = _best(cs, game)
            cells.append({"cycle": cycle, "best": best})
            if best is not None:
                cell_bests.append(best)
        # Apply the same points/secondary/id ordering as _best() across
        # cycles, instead of comparing points alone.
        rows.append({"game": game, "cells": cells, "best": _best(cell_bests, game)})
    return rows


def _streak(sessions: list[AttemptFact], today: date) -> int:
    """Count consecutive local calendar days with at least one attempt.

    Any mode (challenge or bonus) extends the streak. If the player has not
    played today yet, count backwards from yesterday so the streak does not
    look broken before the day is over. Missing today and yesterday yields 0.
    """
    played_days = {s.played_at for s in sessions}
    streak = 0
    cursor = today if today in played_days else today - timedelta(days=1)
    while cursor in played_days:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def build_snapshot(
    user: User,
    cycle: ChallengeCycle | None = None,
    *,
    today: date | None = None,
    sessions: list[AttemptFact] | None = None,
    include_series: bool = False,
    include_comparison: bool = True,
) -> dict:
    """One pass over light attempt facts producing everything the views need.

    ``sessions`` lets a view pre-filter the attempts (for example by dart set);
    omitting it queries all of the user's attempts. ``include_series`` is only
    switched on by Progress, which draws charts; ``include_comparison`` can be
    disabled for the home page because the matrix is only rendered on Progress.
    The snapshot indexes its facts once (game, cycle, cycle+game) so summary,
    all-time game cards and comparison rows do not rescan the attempt list.
    """
    today = today or user_today(user)
    if sessions is None:
        sessions = load_sessions(user.id)
    cycles = sorted(user.cycles, key=lambda c: (c.start_date, c.number))
    active_cycle = cycle or user.cycle_on(today) or (cycles[-1] if cycles else None)

    # Build the three indexes the rest of this function and the comparison
    # matrix reuse. Bonus attempts only participate in game_sessions.
    cycle_sessions: dict[int, list[AttemptFact]] = defaultdict(list)
    comparison_sessions: dict[tuple[int, str], list[AttemptFact]] = defaultdict(list)
    game_sessions: dict[str, list[AttemptFact]] = defaultdict(list)
    for session in sessions:
        game_sessions[session.game_slug].append(session)
        if session.mode == "challenge":
            cycle_sessions[session.cycle_id].append(session)
            comparison_sessions[(session.cycle_id, session.game_slug)].append(session)
    cycle_summaries = [
        _cycle_summary(c, sessions, today, cycle_sessions=cycle_sessions.get(c.id, []))
        for c in cycles
    ]
    # Find the summary for the selected/active cycle; fall back to the latest
    # cycle if the requested cycle was deleted or the user has no cycles yet.
    summary = next(
        (s for s in cycle_summaries if active_cycle and s["cycle"].id == active_cycle.id),
        cycle_summaries[-1] if cycle_summaries else None,
    )

    # All-time game cards use facts across every cycle/mode; split into
    # challenge and bonus lists for the dashboard/progress templates.
    all_time_games = [
        game_stats(
            game,
            game_sessions.get(game.slug, []),
            include_series=include_series,
        )
        for game in ALL_GAMES
    ]
    challenge_games = [entry for entry in all_time_games if not entry["game"].is_bonus]
    bonus_games = [entry for entry in all_time_games if entry["game"].is_bonus]
    game_best_total = sum(entry["best_points"] for entry in challenge_games)

    # Active-cycle view helpers: the current week's summary (for the hero
    # card), the next week's summary (if it exists), and today's gate unlock.
    # ``_cycle_summary`` already provides all 24 week dicts in order.
    active_week = current_week(active_cycle, today) if active_cycle else 1
    unlocked = (
        weekly_unlocked(user, active_cycle, today) if active_cycle else False
    )
    active_summary = summary["weeks"][active_week - 1] if summary else None
    next_up = summary["weeks"][active_week] if summary and active_week < 24 else None
    # Latest eight attempts (any mode) for the dashboard's recent-activity list.
    recent = sorted(sessions, key=lambda s: (s.played_at, s.id), reverse=True)[:8]

    return {
        "today": today,
        "sessions": sessions,
        "cycles": cycles,
        "cycle_summaries": cycle_summaries,
        "cycle": active_cycle,
        "summary": summary,
        "weeks": summary["weeks"] if summary else [],
        "weeks_played": summary["weeks_played"] if summary else 0,
        "program_score": summary["program_score"] if summary else 0,
        "program_pct": summary["program_pct"] if summary else 0,
        "program_max": summary["program_max"] if summary else 0,
        "cycle_game_best_total": summary["game_best_total"] if summary else 0,
        "cycle_darts_thrown": summary["darts_thrown"] if summary else 0,
        "darts_thrown": sum(s.darts_thrown for s in sessions),
        "current_week": active_week,
        "active": active_summary,
        "next_up": next_up,
        "unlocked_today": unlocked,
        "games": challenge_games,
        "bonus_games": bonus_games,
        "all_games": all_time_games,
        "game_best_total": game_best_total,
        "game_pct": (game_best_total / sum(g.max_points or 0 for g in GAMES) * 100)
        if GAMES
        else 0,
        "sessions_count": len(sessions),
        "streak": _streak(sessions, today),
        "recent": recent,
        "total_max": sum(g.max_points or 0 for g in GAMES),
        "cycle_comparison": _cycle_comparison(
            cycles, sessions, indexed_sessions=comparison_sessions
        )
        if include_comparison
        else [],
    }


def cycle_choices(snapshot: dict) -> list[dict]:
    """Cycle summaries worth showing in a cycle selector.

    Archived cycles appear only when they have attempts; the currently selected
    cycle is always included so an empty fresh cycle is selectable/visible.
    Order matches ``snapshot["cycles"]`` (chronological by start date/number).
    """
    return [
        s
        for s in snapshot["cycle_summaries"]
        if s["attempts"]
        or (snapshot["cycle"] and s["cycle"].id == snapshot["cycle"].id)
    ]
