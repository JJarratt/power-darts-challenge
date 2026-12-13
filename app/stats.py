"""Aggregations for the dashboard, program grid and progress charts."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from .cycles import current_week, game_for_cycle_week, weekly_unlocked
from .games import ALL_GAMES, GAMES, GAME_BY_SLUG, Game
from .models import ChallengeCycle, PlaySession, User


def _darts(session: PlaySession) -> int:
    """Darts actually thrown in a stored attempt."""
    game = GAME_BY_SLUG.get(session.game_slug)
    return game.darts_for_visits(session.visits) if game else 0


def _best(sessions: list[PlaySession], game: Game) -> PlaySession | None:
    if not sessions:
        return None
    if game.lower_is_better:
        return min(sessions, key=lambda s: (s.points, s.secondary, s.id))
    return max(sessions, key=lambda s: (s.points, s.secondary, -s.id))


def load_sessions(user_id: int) -> list[PlaySession]:
    """Sessions that count towards stats.

    Casual challenge play has been retired. Older databases may still contain
    ``casual`` rows; keeping them out here means they never influence PBs,
    streaks or totals, while History can still list them under all modes.
    """
    return (
        PlaySession.query.filter(
            PlaySession.user_id == user_id,
            PlaySession.mode.in_(("challenge", "bonus")),
        )
        .order_by(PlaySession.played_at.asc(), PlaySession.id.asc())
        .all()
    )


def filter_by_dart_set(
    sessions: list[PlaySession], dart_set_name: str
) -> list[PlaySession]:
    """Sessions recorded with a particular set name ('' means no set)."""
    return [s for s in sessions if (s.dart_set_name or "") == dart_set_name]


def dart_set_options(
    sessions: list[PlaySession], sets: list
) -> list[str]:
    """Every set name worth offering in a filter, newest feature first."""
    names = {s.dart_set_name for s in sessions if s.dart_set_name}
    names.update(item.name for item in sets)
    return sorted(names, key=str.lower)


def dart_set_breakdown(sessions: list[PlaySession]) -> list[dict]:
    """Attempts, darts and last use grouped by the recorded set name."""
    groups: dict[str, dict] = {}
    for session in sessions:
        name = session.dart_set_name or ""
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
        row["darts"] += _darts(session)
        if row["last_played"] is None or session.played_at > row["last_played"]:
            row["last_played"] = session.played_at
    return sorted(
        groups.values(),
        key=lambda row: (row["name"] == "", row["name"].lower()),
    )


def game_stats(
    game: Game, sessions: list[PlaySession], variant: str | None = None
) -> dict:
    """Stats for one game, optionally restricted to a variant."""
    gs = [
        s
        for s in sessions
        if s.game_slug == game.slug and (variant is None or s.variant == variant)
    ]
    ordered = sorted(gs, key=lambda s: (s.played_at, s.id))
    best = _best(gs, game)
    points = [s.points for s in gs]
    stats = {
        "game": game,
        "attempts": len(gs),
        "darts_thrown": sum(game.darts_for_visits(s.visits) for s in gs),
        "best": best,
        "best_points": best.points if best else 0,
        "best_secondary": best.secondary if best else 0,
        "average": round(sum(points) / len(points), 1) if points else 0,
        "last_played": ordered[-1].played_at if ordered else None,
        "series": [(s.played_at, s.points, s.id) for s in ordered],
        "variant": variant or "",
        "variant_stats": {},
    }
    for v in game.variants:
        v_sessions = [s for s in gs if s.variant == v.key]
        v_best = _best(v_sessions, game)
        stats["variant_stats"][v.key] = {
            "variant": v,
            "attempts": len(v_sessions),
            "darts_thrown": sum(game.darts_for_visits(s.visits) for s in v_sessions),
            "best": v_best,
            "best_points": v_best.points if v_best else 0,
            "best_secondary": v_best.secondary if v_best else 0,
            "average": round(
                sum(s.points for s in v_sessions) / len(v_sessions), 1
            )
            if v_sessions
            else 0,
            "last_played": max(
                (s.played_at for s in v_sessions), default=None
            ),
            "series": [
                (s.played_at, s.points, s.id)
                for s in sorted(v_sessions, key=lambda s: (s.played_at, s.id))
            ],
        }
    return stats


def week_summary(
    cycle: ChallengeCycle,
    week: int,
    sessions: list[PlaySession],
    *,
    today: date | None = None,
    matching_sessions: list[PlaySession] | None = None,
) -> dict:
    game = game_for_cycle_week(cycle, week)
    candidates = [s for s in sessions if s.week_index == week] if matching_sessions is None else matching_sessions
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
    sessions: list[PlaySession],
    today: date,
    *,
    cycle_sessions: list[PlaySession] | None = None,
) -> dict:
    challenge = (
        [s for s in sessions if s.mode == "challenge" and s.cycle_id == cycle.id]
        if cycle_sessions is None
        else [s for s in cycle_sessions if s.mode == "challenge"]
    )
    by_week: dict[int, list[PlaySession]] = defaultdict(list)
    by_game: dict[str, list[PlaySession]] = defaultdict(list)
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
        "darts_thrown": sum(_darts(s) for s in challenge),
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
    sessions: list[PlaySession],
    *,
    indexed_sessions: dict[tuple[int, str], list[PlaySession]] | None = None,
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


def _streak(sessions: list[PlaySession], today: date) -> int:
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
    sessions: list[PlaySession] | None = None,
) -> dict:
    """One pass over a user's sessions producing everything the views need.

    ``sessions`` lets a view pre-filter the attempts (for example by dart set);
    the daily gate and cycle maths still query the database directly.
    """
    today = today or date.today()
    if sessions is None:
        sessions = load_sessions(user.id)
    cycles = sorted(user.cycles, key=lambda c: (c.start_date, c.number))
    active_cycle = cycle or user.cycle_on(today) or (cycles[-1] if cycles else None)

    # Index once instead of rescanning every attempt for every cycle and game.
    cycle_sessions: dict[int, list[PlaySession]] = defaultdict(list)
    comparison_sessions: dict[tuple[int, str], list[PlaySession]] = defaultdict(list)
    game_sessions: dict[str, list[PlaySession]] = defaultdict(list)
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

    all_time_games = [game_stats(game, game_sessions.get(game.slug, [])) for game in ALL_GAMES]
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
        "darts_thrown": sum(_darts(s) for s in sessions),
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
        ),
    }


def cycle_choices(snapshot: dict) -> list[dict]:
    return [
        s
        for s in snapshot["cycle_summaries"]
        if s["attempts"]
        or (snapshot["cycle"] and s["cycle"].id == snapshot["cycle"].id)
    ]
