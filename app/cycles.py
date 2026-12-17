"""Calendar cycles, Monday-based weeks and the daily challenge gate."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func
from sqlalchemy.orm.attributes import flag_modified

from .extensions import db
from .games import GAME_BY_SLUG, PROGRAM_SEQUENCE, WEEKS, Game, phase_for_week
from .models import ChallengeCycle, PlaySession, User, user_today


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def next_monday(day: date | None = None) -> date:
    day = day or date.today()
    return monday_of(day) + timedelta(days=7)


def _create_cycle(user: User, start: date, number: int) -> ChallengeCycle:
    cycle = ChallengeCycle(
        user=user,
        number=number,
        start_date=start,
        program_sequence=list(PROGRAM_SEQUENCE),
    )
    db.session.add(cycle)
    db.session.flush()
    return cycle


def ensure_cycle(user: User, today: date | None = None) -> ChallengeCycle:
    """Return the cycle covering today, creating or rolling cycles as needed.

    The rollover is lazy: the first request after a cycle's 24 weeks starts the
    next cycle on the following Monday. This keeps the app cron-free.
    """
    today = today or user_today(user)
    cycles = sorted(user.cycles, key=lambda c: (c.start_date, c.number))
    if not cycles:
        return _create_cycle(user, monday_of(today), 1)

    covering = [
        c
        for c in cycles
        if c.start_date <= today and (c.end_date is None or c.end_date >= today)
    ]
    if covering:
        cycle = max(covering, key=lambda c: (c.start_date, c.number))
        # Before the first saved challenge attempt, week 1 keeps sliding to
        # the current Monday so an empty start week never counts against the
        # player. Once the program has started, the dates are frozen. Only
        # ask the database when the marker is missing, and only for the
        # earliest played date -- never load the attempts themselves.
        if cycle.program_started_at is None:
            cycle.program_started_at = (
                db.session.query(func.min(PlaySession.played_at))
                .filter_by(cycle_id=cycle.id, mode="challenge")
                .scalar()
            )
        started = cycle.program_started_at is not None
        if not started and cycle.end_date is None and not cycle.week_dates:
            monday = monday_of(today)
            if monday > cycle.start_date:
                cycle.start_date = monday
        # Keep rolling while the newly created cycle is also in the past. A
        # single step left users absent for more than 48 weeks in a stale cycle.
        while cycle.end_date is None and today > cycle.scheduled_end:
            cycle.end_date = cycle.scheduled_end
            cycle = _create_cycle(
                user, cycle.scheduled_end + timedelta(days=1), cycle.number + 1
            )
        _auto_skip_stale_gaps(cycle, today)
        return cycle

    future = [c for c in cycles if c.start_date > today]
    past = [c for c in cycles if c.start_date <= today]
    if future and past:
        # A manually scheduled cycle is waiting; the previous one covers today.
        return max(past, key=lambda c: (c.start_date, c.number))
    if future:
        return min(future, key=lambda c: (c.start_date, c.number))

    # The latest cycle has finished. Roll forward until one covers today.
    cycle = max(cycles, key=lambda c: (c.start_date, c.number))
    guard = 0
    while cycle.end_date is not None and cycle.end_date < today:
        start = cycle.end_date + timedelta(days=1)
        cycle = _create_cycle(user, start, cycle.number + 1)
        guard += 1
        if guard > 200:  # pragma: no cover - defensive
            break
        if cycle.start_date <= today <= cycle.scheduled_end:
            break
    if cycle.end_date is None and today > cycle.scheduled_end:
        cycle.end_date = cycle.scheduled_end
        cycle = _create_cycle(
            user, cycle.scheduled_end + timedelta(days=1), cycle.number + 1
        )
    return cycle


def current_week(cycle: ChallengeCycle, today: date | None = None) -> int:
    return cycle.week_for(today or user_today(cycle.user))


def current_phase(cycle: ChallengeCycle, today: date | None = None) -> int:
    """The phase (1 or 2) containing today within this cycle."""
    return phase_for_week(current_week(cycle, today))


def week_in_current_phase(
    cycle: ChallengeCycle, week: int, today: date | None = None
) -> bool:
    return phase_for_week(week) == current_phase(cycle, today)


def phase_locked_message(
    cycle: ChallengeCycle, week: int, today: date | None = None
) -> str | None:
    """Why a week is phase-locked today, or None when it is in phase."""
    if week_in_current_phase(cycle, week, today):
        return None
    if phase_for_week(week) == 2:
        starts = cycle.week_start(13)
        return (
            f"Phase 2 begins on {starts:%d %b %Y}. "
            "Until then, only Phase 1 weeks can be played."
        )
    return "Phase 1 is complete and locked during Phase 2."


def game_for_cycle_week(cycle: ChallengeCycle, week: int) -> Game:
    if not 1 <= week <= WEEKS:
        raise ValueError(f"week must be between 1 and {WEEKS}")
    slugs = cycle.sequence()
    slug = slugs[week - 1]
    game = GAME_BY_SLUG.get(slug)
    if game is None:  # pragma: no cover - defensive against edited data
        raise ValueError(f"unknown game in program sequence: {slug}")
    return game


def weekly_unlocked(
    user: User, cycle: ChallengeCycle, today: date | None = None
) -> bool:
    """Has the user saved a challenge attempt for today's weekly game?"""
    today = today or user_today(user)
    week = current_week(cycle, today)
    return (
        db.session.query(PlaySession.id)
        .filter_by(
            user_id=user.id,
            cycle_id=cycle.id,
            mode="challenge",
            week_index=week,
            played_at=today,
        )
        .first()
        is not None
    )


def gate_status(
    user: User, cycle: ChallengeCycle, today: date | None = None
) -> dict:
    """Describe today's challenge gate for the template layer."""
    today = today or user_today(user)
    week = current_week(cycle, today)
    unlocked = weekly_unlocked(user, cycle, today)
    game = game_for_cycle_week(cycle, week)
    return {
        "week": week,
        "game": game,
        "unlocked": unlocked,
        "week_start": cycle.week_start(week),
        "week_end": cycle.week_end(week),
    }


def played_calendar_weeks(cycle: ChallengeCycle) -> set[int]:
    """Week numbers with at least one saved challenge attempt in that week."""
    starts = [cycle.week_start(week) for week in range(1, WEEKS + 1)]
    ends = [start + timedelta(days=6) for start in starts]
    weeks: set[int] = set()
    played_dates = db.session.query(PlaySession.played_at).filter_by(
        cycle_id=cycle.id, mode="challenge"
    )
    for (played_at,) in played_dates:
        for index, (start, end) in enumerate(zip(starts, ends), start=1):
            if start <= played_at <= end:
                weeks.add(index)
                break
    return weeks


def missed_weeks(cycle: ChallengeCycle, today: date | None = None) -> list[int]:
    """Completed weeks since the last played week with no saved attempt."""
    if cycle.program_started_at is None:
        return []
    today = today or user_today(cycle.user)
    current = cycle.week_for(today)
    played = played_calendar_weeks(cycle)
    if not played:
        return []
    skipped = set(cycle.skipped_weeks or [])
    latest = max(played)
    return [
        week
        for week in range(latest + 1, current)
        if week not in played and week not in skipped
    ]


def challenge_week_states(
    user: User, cycle: ChallengeCycle, today: date | None = None
) -> dict[int, dict]:
    """Return the gate/lock state for every week of the active cycle.

    One source of truth for the API, page routes and template tiles: phase
    dates, skipped/missed weeks, today's weekly gate and the resulting lock.
    """
    today = today or user_today(user)
    current = current_week(cycle, today)
    current_phase_number = phase_for_week(current)
    unlocked = weekly_unlocked(user, cycle, today)
    skipped = set(cycle.skipped_weeks or [])
    missed = set(missed_weeks(cycle, today)) - skipped
    states: dict[int, dict] = {}
    for week in range(1, WEEKS + 1):
        phase_locked = phase_for_week(week) != current_phase_number
        phase_message = (
            phase_locked_message(cycle, week, today) if phase_locked else None
        )
        gate_locked = week != current and not unlocked
        week_skipped = week in skipped
        week_missed = week in missed
        states[week] = {
            "week": week,
            "is_current": week == current,
            "phase_locked": phase_locked,
            "phase_message": phase_message,
            "gate_locked": gate_locked,
            "gate_message": (
                "Play this week's challenge first to unlock the rest of today."
                if gate_locked
                else None
            ),
            "skipped": week_skipped,
            "missed": week_missed,
            "locked": week_skipped or week_missed or phase_locked or gate_locked,
            "unlocked": unlocked,
        }
    return states


def _auto_skip_stale_gaps(cycle: ChallengeCycle, today: date) -> list[int]:
    """Any unplayed week before the latest activity is permanently skipped."""
    if cycle.program_started_at is None:
        return []
    played = played_calendar_weeks(cycle)
    if not played:
        return []
    latest = max(played)
    current = cycle.week_for(today)
    skipped = set(cycle.skipped_weeks or [])
    stale = [
        week
        for week in range(1, min(current, WEEKS + 1))
        if week not in played and week < latest and week not in skipped
    ]
    if stale:
        cycle.skipped_weeks = sorted(skipped | set(stale))
        flag_modified(cycle, "skipped_weeks")
    return stale


def skip_missed(cycle: ChallengeCycle, today: date | None = None) -> list[int]:
    """Mark currently missed trailing weeks as skipped; returns them."""
    missed = missed_weeks(cycle, today)
    if missed:
        cycle.skipped_weeks = sorted(set(cycle.skipped_weeks or []) | set(missed))
        flag_modified(cycle, "skipped_weeks")
    return missed


def resume_missed(cycle: ChallengeCycle, today: date | None = None) -> int | None:
    """Pause the calendar: shift week dates so the first missed week is current."""
    missed = missed_weeks(cycle, today)
    if not missed:
        return None
    today = today or user_today(cycle.user)
    first = missed[0]
    dates = cycle.dates()
    current_monday = monday_of(today)
    shift_weeks = (current_monday - dates[first - 1]).days // 7
    if shift_weeks <= 0:
        return None
    shifted = [
        start + timedelta(weeks=shift_weeks) if index >= first - 1 else start
        for index, start in enumerate(dates)
    ]
    cycle.week_dates = [start.isoformat() for start in shifted]
    cycle.skipped_weeks = [
        week for week in (cycle.skipped_weeks or []) if week < first
    ]
    flag_modified(cycle, "week_dates")
    flag_modified(cycle, "skipped_weeks")
    return first


def gap_info(cycle: ChallengeCycle, today: date | None = None) -> dict | None:
    missed = missed_weeks(cycle, today)
    if not missed:
        return None
    return {
        "weeks": missed,
        "first": missed[0],
        "last": missed[-1],
        "start_date": cycle.week_start(missed[0]),
        "end_date": cycle.week_end(missed[-1]),
    }


def _reuse_empty_cycle(cycle: ChallengeCycle, start: date) -> ChallengeCycle:
    """Move an attempt-free cycle to a new start with a clean calendar.

    Clearing the per-cycle calendar markers matters when every attempt was
    deleted from a previously started, resumed, or skipped cycle: stale
    ``week_dates``/``skipped_weeks`` would otherwise keep applying to the
    reused cycle and week 1 would stay frozen.
    """
    cycle.start_date = start
    cycle.end_date = None
    cycle.program_sequence = list(PROGRAM_SEQUENCE)
    cycle.program_started_at = None
    cycle.week_dates = None
    cycle.skipped_weeks = []
    db.session.flush()
    return cycle


def reset_cycle(
    user: User, start_date: date, today: date | None = None
) -> ChallengeCycle:
    """Start a new cycle, archiving the current one.

    The chosen date snaps to its Monday. Old attempts stay attached to the old
    cycle so all-time statistics survive. A cycle with no attempts can simply
    be moved, unless the new start is in the future -- then the current cycle
    keeps running until the scheduled Monday.
    """
    today = today or user_today(user)
    start = monday_of(start_date)
    current = ensure_cycle(user, today)
    if current.start_date <= today and start <= current.start_date:
        raise ValueError("Choose a start date after the current challenge began.")

    # A second reset replaces empty scheduled cycles instead of accumulating
    # overlapping futures. Never delete a scheduled cycle that has attempts.
    scheduled = [
        c for c in user.cycles if c.start_date > today and c.id != current.id
    ]
    if current.start_date > today and current.sessions:
        raise ValueError(
            "A scheduled challenge already has attempts and cannot be replaced."
        )
    if any(c.sessions for c in scheduled):
        raise ValueError(
            "A scheduled challenge already has attempts and cannot be replaced."
        )
    for pending in scheduled:
        db.session.delete(pending)
    if scheduled:
        db.session.flush()

    if current.start_date > today:
        _reuse_empty_cycle(current, start)
        return current

    if not current.sessions and start <= today:
        _reuse_empty_cycle(current, start)
        return current

    current.end_date = start - timedelta(days=1)
    number = current.number + 1
    existing = {c.number for c in user.cycles}
    while number in existing:
        number += 1
    return _create_cycle(user, start, number)
