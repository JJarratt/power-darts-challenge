"""Aggregations for the dashboard, program grid and progress charts.

The snapshot is built from lightweight attempt facts -- only the columns the
views display, never the stored dart lists -- so page cost stays flat as
history grows. Progress opts into per-attempt chart series explicitly.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func

from .cycles import current_week, game_for_cycle_week, weekly_unlocked
from .extensions import db
from .games import ALL_GAMES, GAMES, GAME_BY_SLUG, Game
from .models import ChallengeCycle, PlaySession, User, user_today

# Only Double Trouble records exact double attempts for a checkout summary.
CHECKOUT_GAME_SLUGS = frozenset({"double-trouble"})


@dataclass(frozen=True)
class CycleRef:
    """The only cycle detail an attempt row renders: its number."""

    number: int


@dataclass(frozen=True)
class AttemptFact:
    """One attempt without its dart-by-dart JSON."""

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

    @property
    def visits(self):  # templates may still reference it defensively
        return None


def _darts_from_visits(session: PlaySession) -> int:
    game = GAME_BY_SLUG.get(session.game_slug)
    return game.darts_for_visits(session.visits) if game else 0


def _fact(session: PlaySession) -> AttemptFact:
    """Convert a full ORM row (tests, legacy callers) to a light fact."""
    return AttemptFact(
        id=session.id,
        game_slug=session.game_slug,
        mode=session.mode,
        variant=session.variant or "",
        cycle_id=session.cycle_id,
        week_index=session.week_index,
        played_at=session.played_at,
        points=session.points,
        secondary=session.secondary,
        dart_set_name=session.dart_set_name or "",
        darts_thrown=session.darts_thrown
        if session.darts_thrown is not None
        else _darts_from_visits(session),
        cycle=CycleRef(session.cycle.number) if session.cycle else None,
    )


def load_sessions(
    user_id: int,
    *,
    mode: str | None = None,
    game_slug: str | None = None,
    cycle_id: int | None = None,
    week_index: int | None = None,
) -> list[AttemptFact]:
    """Every attempt that counts towards stats, as light facts.

    Optional filters let individual pages load only what they show.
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


def _facts(sessions: list) -> list[AttemptFact]:
    return [s if isinstance(s, AttemptFact) else _fact(s) for s in sessions]


def filter_by_dart_set(
    sessions: list[AttemptFact], dart_set_name: str
) -> list[AttemptFact]:
    """Attempts recorded with a particular set name ('' means no set)."""
    return [s for s in sessions if s.dart_set_name == dart_set_name]


def dart_set_options(
    sessions: list[AttemptFact], sets: list
) -> list[str]:
    """Every set name worth offering in a filter, newest feature first."""
    names = {s.dart_set_name for s in sessions if s.dart_set_name}
    names.update(item.name for item in sets)
    return sorted(names, key=str.lower)


def dart_set_breakdown(sessions: list[AttemptFact]) -> list[dict]:
    """Attempts, darts and last use grouped by the recorded set name."""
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
    if not sessions:
        return None
    if game.lower_is_better:
        return min(sessions, key=lambda s: (s.points, s.secondary, s.id))
    return max(sessions, key=lambda s: (s.points, s.secondary, -s.id))


def _checkout_stats(game: Game, sessions: list[AttemptFact]) -> dict | None:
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
    """
    if game.slug != "double-trouble":
        return None
    targets = tuple(game.visit_targets)
    sessions = PlaySession.query.filter_by(
        user_id=user_id, game_slug=game.slug
    ).all()
    attempts = 0
    hits = [0] * len(targets)
    for session in sessions:
        visits = session.visits or []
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
    only the rounds reached.
    """
    sessions = PlaySession.query.filter_by(
        user_id=user_id, game_slug=game.slug
    ).all()
    variants = {
        variant.key: {"hits": 0, "opportunities": 0}
        for variant in game.variants
    }
    combined = {"hits": 0, "opportunities": 0}
    for session in sessions:
        visits = session.visits or []
        double_rounds = min(len(visits), 20)
        hits = sum(
            value
            for value in visits[:20]
            if isinstance(value, int) and not isinstance(value, bool)
        )
        opportunities = double_rounds * game.darts_per_visit
        combined["hits"] += hits
        combined["opportunities"] += opportunities
        bucket = variants.get(session.variant or game.default_variant)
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
    """Derived visit stats for games 10-12 (171s, 180s, Bully miss rate)."""
    if game.slug not in {"switch-hitter", "trebles-for-show", "bully-bully"}:
        return None
    sessions = PlaySession.query.filter_by(
        user_id=user_id, game_slug=game.slug
    ).all()
    if game.slug == "bully-bully":
        misses = 0
        total = 0
        for session in sessions:
            for visit in session.visits or []:
                if not isinstance(visit, (list, tuple)):
                    continue
                total += len(visit)
                misses += sum(1 for value in visit if value == 0)
        pct = round(misses / total * 100) if total else 0
        return {"label": "Miss rate", "value": pct, "suffix": "%"}

    target = game.bonus_dart_value
    count = 0
    for session in sessions:
        for visit in session.visits or []:
            if (
                isinstance(visit, (list, tuple))
                and len(visit) == 3
                and all(value == target for value in visit)
            ):
                count += 1
    label = "171s" if game.slug == "switch-hitter" else "180s"
    return {"label": label, "value": count, "suffix": ""}


def game_stats(
    game: Game,
    sessions: list[AttemptFact],
    variant: str | None = None,
    *,
    include_series: bool = True,
) -> dict:
    """Stats for one game, optionally restricted to a variant."""
    sessions = _facts(sessions)
    gs = [
        s
        for s in sessions
        if s.game_slug == game.slug and (variant is None or s.variant == variant)
    ]
    ordered = sorted(gs, key=lambda s: (s.played_at, s.id))
    best = _best(gs, game)
    stats = {
        "game": game,
        "attempts": len(gs),
        "darts_thrown": sum(s.darts_thrown for s in gs),
        "best": best,
        "best_points": best.points if best else 0,
        "best_secondary": best.secondary if best else 0,
        "average": round(sum(s.points for s in gs) / len(gs), 1) if gs else 0,
        "average_secondary": round(
            sum(s.secondary for s in gs) / len(gs), 1
        )
        if gs
        else 0.0,
        "checkout": _checkout_stats(game, gs),
        "last_played": ordered[-1].played_at if ordered else None,
        "series": [
            (s.played_at, s.points, s.id) for s in ordered
        ]
        if include_series
        else [],
        "variant": variant or "",
        "variant_stats": {},
    }
    for v in game.variants:
        v_sessions = [s for s in gs if s.variant == v.key]
        v_best = _best(v_sessions, game)
        v_ordered = sorted(v_sessions, key=lambda s: (s.played_at, s.id))
        stats["variant_stats"][v.key] = {
            "variant": v,
            "attempts": len(v_sessions),
            "darts_thrown": sum(s.darts_thrown for s in v_sessions),
            "best": v_best,
            "best_points": v_best.points if v_best else 0,
            "best_secondary": v_best.secondary if v_best else 0,
            "average": round(
                sum(s.points for s in v_sessions) / len(v_sessions), 1
            )
            if v_sessions
            else 0,
            "average_secondary": round(
                sum(s.secondary for s in v_sessions) / len(v_sessions), 1
            )
            if v_sessions
            else 0.0,
            "last_played": v_ordered[-1].played_at if v_ordered else None,
            "series": [
                (s.played_at, s.points, s.id) for s in v_ordered
            ]
            if include_series
            else [],
        }
    return stats


def week_summary(
    cycle: ChallengeCycle,
    week: int,
    sessions: list[AttemptFact],
    *,
    today: date | None = None,
    matching_sessions: list[AttemptFact] | None = None,
) -> dict:
    game = game_for_cycle_week(cycle, week)
    sessions = _facts(sessions)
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
    return sum(w["best_points"] for w in weeks)


def _cycle_games(cycle: ChallengeCycle) -> list[Game]:
    """Unique games used by a cycle, in program order."""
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
    challenge = (
        [s for s in sessions if s.mode == "challenge" and s.cycle_id == cycle.id]
        if cycle_sessions is None
        else [s for s in cycle_sessions if s.mode == "challenge"]
    )
    by_week: dict[int, list[AttemptFact]] = defaultdict(list)
    by_game: dict[str, list[AttemptFact]] = defaultdict(list)
    for session in challenge:
        by_week[session.week_index].append(session)
        by_game[session.game_slug].append(session)
    weeks = [
        week_summary(cycle, w, challenge, today=today, matching_sessions=by_week.get(w, []))
        for w in range(1, 25)
    ]
    program_score = _program_score(weeks)
    program_max = sum(
        game_for_cycle_week(cycle, w).max_points or 0 for w in range(1, 25)
    )
    best_total = 0
    cycle_games = _cycle_games(cycle)
    for game in cycle_games:
        gs = by_game.get(game.slug, [])
        best = _best(gs, game)
        best_total += best.points if best else 0
    max_total = sum(game.max_points or 0 for game in cycle_games)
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
        "game_max_total": max_total,
        "game_pct": (best_total / max_total * 100) if max_total else 0,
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
    rows = []
    challenge = [s for s in sessions if s.mode == "challenge"]
    if indexed_sessions is None:
        indexed_sessions = defaultdict(list)
        for session in challenge:
            indexed_sessions[(session.cycle_id, session.game_slug)].append(session)
    for game in GAMES:
        cells = []
        best_ever = None
        for cycle in cycles:
            cs = indexed_sessions.get((cycle.id, game.slug), [])
            best = _best(cs, game)
            cells.append({"cycle": cycle, "best": best})
            if best and (
                best_ever is None
                or (
                    best.points < best_ever.points
                    if game.lower_is_better
                    else best.points > best_ever.points
                )
            ):
                best_ever = best
        rows.append({"game": game, "cells": cells, "best": best_ever})
    return rows


def _streak(sessions: list[AttemptFact], today: date) -> int:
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

    ``sessions`` lets a view pre-filter the attempts (for example by dart set).
    ``include_series`` is only switched on by Progress, which draws charts.
    """
    today = today or user_today(user)
    if sessions is None:
        sessions = load_sessions(user.id)
    sessions = _facts(sessions)
    cycles = sorted(user.cycles, key=lambda c: (c.start_date, c.number))
    active_cycle = cycle or user.cycle_on(today) or (cycles[-1] if cycles else None)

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
    summary = next(
        (s for s in cycle_summaries if active_cycle and s["cycle"].id == active_cycle.id),
        cycle_summaries[-1] if cycle_summaries else None,
    )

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

    active_week = current_week(active_cycle, today) if active_cycle else 1
    unlocked = (
        weekly_unlocked(user, active_cycle, today) if active_cycle else False
    )
    active_summary = summary["weeks"][active_week - 1] if summary else None
    next_up = summary["weeks"][active_week] if summary and active_week < 24 else None
    week_by_game = {
        week["game"].slug: week["week"]
        for week in (summary["weeks"] if summary else [])
    }

    recent = sorted(sessions, key=lambda s: (s.played_at, s.id), reverse=True)[:8]

    selectable = [
        s
        for s in cycle_summaries
        if s["attempts"] or (active_cycle and s["cycle"].id == active_cycle.id)
    ]

    return {
        "today": today,
        "sessions": sessions,
        "cycles": cycles,
        "selectable_cycles": selectable,
        "cycle_summaries": cycle_summaries,
        "cycle": active_cycle,
        "summary": summary,
        "weeks": summary["weeks"] if summary else [],
        "weeks_played": summary["weeks_played"] if summary else 0,
        "program_score": summary["program_score"] if summary else 0,
        "program_pct": summary["program_pct"] if summary else 0,
        "program_max": summary["program_max"] if summary else 0,
        "cycle_game_best_total": summary["game_best_total"] if summary else 0,
        "cycle_game_pct": summary["game_pct"] if summary else 0,
        "cycle_darts_thrown": summary["darts_thrown"] if summary else 0,
        "darts_thrown": sum(s.darts_thrown for s in sessions),
        "current_week": active_week,
        "week_by_game": week_by_game,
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
    return [
        s
        for s in snapshot["cycle_summaries"]
        if s["attempts"]
        or (snapshot["cycle"] and s["cycle"].id == snapshot["cycle"].id)
    ]
