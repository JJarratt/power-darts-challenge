"""Calendar cycles, Monday-based weeks and the daily challenge gate.

A challenge cycle is 24 Monday-based weeks split into two 12-week phases. All
calendar rules live here so page routes, the save API and templates agree on
which weeks are playable:

* Before the first saved challenge attempt, week 1 slides forward to the current
  Monday so an empty start week never counts as a miss.
* A week is played once a challenge attempt exists on any date within that
  week (using the cycle's possibly paused ``week_dates``).
* Completed unplayed weeks before the latest activity are missed and block new
  saves until the player chooses Skip or Resume. Skipping marks them locked;
  resuming pauses the calendar by shifting the remaining weeks forward to align
  the first missed week with today.
* Today's weekly game must be attempted before other same-phase weeks unlock
  for the rest of that local day.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func
from sqlalchemy.orm.attributes import flag_modified

from .extensions import db
from .games import GAME_BY_SLUG, PROGRAM_SEQUENCE, WEEKS, Game, phase_for_week
from .models import ChallengeCycle, PlaySession, User, user_today


def monday_of(day: date) -> date:
    """Return the Monday at the start of ``day``'s ISO week."""
    return day - timedelta(days=day.weekday())


def next_monday(day: date | None = None) -> date:
    """Return the Monday after ``day``'s week (defaults to host local today)."""
    day = day or date.today()
    return monday_of(day) + timedelta(days=7)


def _create_cycle(user: User, start: date, number: int) -> ChallengeCycle:
    """Add a new cycle snapshotting the current program sequence.

    The caller owns the transaction; ``flush`` only assigns an ID so callers
    can reference the cycle immediately within the same session.
    """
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

    Callers that need the mutation committed must commit their transaction
    (page GETs do this in ``routes._cycle_for_request``; the save API commits
    explicitly before validation so calendar progress is never rolled back).
    """
    today = today or user_today(user)
    # Sort in Python because relationship ordering alone cannot break ties by
    # both start date and number when legacy cycles overlap.
    cycles = sorted(user.cycles, key=lambda c: (c.start_date, c.number))
    if not cycles:
        return _create_cycle(user, monday_of(today), 1)

    # Prefer a cycle whose inclusive [start_date, end_date] range covers today.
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
        # Legacy rows may lack program_started_at even though attempts exist;
        # recover the earliest played date lazily. MIN(played_at) keeps this a
        # single aggregate query instead of loading attempts into memory.
        if cycle.program_started_at is None:
            cycle.program_started_at = (
                db.session.query(func.min(PlaySession.played_at))
                .filter_by(cycle_id=cycle.id, mode="challenge")
                .scalar()
            )
        started = cycle.program_started_at is not None
        # Slide an unused week 1 forward to the current Monday. Do not slide a
        # paused calendar (``week_dates`` already has explicit user-chosen
        # dates) or an already-started program.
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
        # Once the player has returned after a gap, earlier unplayed weeks are
        # permanently stale; auto-skip them so the missed-week prompt only asks
        # about the current trailing gap.
        _auto_skip_stale_gaps(cycle, today)
        return cycle

    # No cycle currently covers today. Distinguish a manually scheduled future
    # cycle from the normal "latest cycle ended" rollover path.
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
            # Bound pathological/cyclic legacy data instead of looping forever
            # on one request; 200 cycles is well beyond a human lifetime.
            break
        if cycle.start_date <= today <= cycle.scheduled_end:
            break
    # The new cycle may also be entirely in the past if the player was absent
    # for a long time; cap it and let the next request roll again.
    if cycle.end_date is None and today > cycle.scheduled_end:
        cycle.end_date = cycle.scheduled_end
        cycle = _create_cycle(
            user, cycle.scheduled_end + timedelta(days=1), cycle.number + 1
        )
    return cycle


def current_week(cycle: ChallengeCycle, today: date | None = None) -> int:
    """Return today's 1-based week within ``cycle``."""
    return cycle.week_for(today or user_today(cycle.user))


def current_phase(cycle: ChallengeCycle, today: date | None = None) -> int:
    """The phase (1 or 2) containing today within this cycle."""
    return phase_for_week(current_week(cycle, today))


def week_in_current_phase(
    cycle: ChallengeCycle, week: int, today: date | None = None
) -> bool:
    """True when ``week`` belongs to today's phase (weeks 1-12 or 13-24)."""
    return phase_for_week(week) == current_phase(cycle, today)


def phase_locked_message(
    cycle: ChallengeCycle, week: int, today: date | None = None
) -> str | None:
    """Why a week is phase-locked today, or None when it is in phase.

    Phase locking is independent of played/missed/skipped status: the whole
    other phase is unavailable for editing/playing until the calendar reaches
    it (phase 2's start date is shown in week 13's customised calendar).
    """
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
    """Resolve the game assigned to a 1-based week from the cycle snapshot."""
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
    # Existence check only: selecting an ID avoids loading attempt rows or
    # their JSON. Matching played_at == today scopes the unlock to the local
    # calendar day; the week_index check prevents an archived cycle's attempt
    # on the same date from unlocking the active cycle.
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
    """Describe today's challenge gate for the template layer.

    Returns the current week, its resolved game, whether today's weekly attempt
    has been saved, and the display start/end dates for that week.
    """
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
    """Week numbers with at least one saved challenge attempt in that week.

    Attempts are matched against the cycle's real (possibly paused) week date
    ranges rather than only their stored ``week_index`` so data remains correct
    after a resume shifts the calendar. Only the ``played_at`` column is loaded
    and each date stops at its first matching range.
    """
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
    """Completed weeks since the last played week with no saved attempt.

    Only a trailing gap after the most recent played week is "missed" and
    prompts for Skip/Resume; earlier holes are auto-skipped once activity has
    moved past them. Weeks already recorded as skipped are excluded, and an
    unstarted program has no missed weeks. Returns week numbers in order.
    """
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

    Each value is a dict with:

    ``is_current``
        1-based week is today's week in this cycle.
    ``phase_locked`` / ``phase_message``
        Week is in the phase that does not contain today, plus the copy shown.
    ``gate_locked`` / ``gate_message``
        Another same-phase week is unavailable until today's weekly game has
        been attempted. Today's week itself is never gate-locked.
    ``skipped`` / ``missed``
        Player-skipped week vs. trailing unplayed gap (mutually exclusive for
        the skipped set because ``missed`` subtracts it).
    ``locked``
        Any of the above reasons applies; this is what templates use to mute
        tiles. ``unlocked`` mirrors today's weekly gate result for convenience.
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
        # Only non-current same-phase weeks depend on today's attempt; current
        # and other-phase locks are handled by separate flags.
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
    """Any unplayed week before the latest activity is permanently skipped.

    Called after a cycle has started. Weeks before ``latest`` can no longer be
    recovered by pausing the calendar because doing so would rewrite history
    the player has already moved beyond, so they become skips instead. The
    current week is never included. Mutates the JSON column with
    ``flag_modified`` and returns the newly skipped weeks.
    """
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
    """Mark currently missed trailing weeks as skipped; returns them.

    Skipped weeks remain visible but lock as 0 points; the player can still
    finish the rest of the phase/cycle. The JSON list mutation must be flagged
    explicitly for SQLAlchemy to detect the change.
    """
    missed = missed_weeks(cycle, today)
    if missed:
        cycle.skipped_weeks = sorted(set(cycle.skipped_weeks or []) | set(missed))
        flag_modified(cycle, "skipped_weeks")
    return missed


def resume_missed(cycle: ChallengeCycle, today: date | None = None) -> int | None:
    """Pause the calendar: shift week dates so the first missed week is current.

    Weeks before ``first`` keep their existing dates (their history/attendance
    is preserved). The first missed week and every later week move forward by
    enough whole weeks that the first missed Monday coincides with the Monday
    of today, effectively giving the player their missed weeks back. Skipped
    markers from ``first`` onward are cleared; earlier skips stay skipped.
    Returns the resumed week number, or ``None`` if nothing changed.
    """
    missed = missed_weeks(cycle, today)
    if not missed:
        return None
    today = today or user_today(cycle.user)
    first = missed[0]
    dates = cycle.dates()
    current_monday = monday_of(today)
    # Both dates are Mondays, so the difference is an exact week count. A
    # non-positive shift would move weeks backwards and is rejected.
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
    """Template-friendly description of the current missed-week gap."""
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
    # Reset the snapshot too: a reset cycle starts the current program fresh.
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
    # Once a real cycle has begun, its start cannot be moved backwards or to
    # the same day; an untouched cycle whose start is still in the future can
    # be rescheduled to another future date.
    if current.start_date <= today and start <= current.start_date:
        raise ValueError("Choose a start date after the current challenge began.")

    # A second reset replaces empty scheduled cycles instead of accumulating
    # overlapping futures. Never delete a scheduled cycle that has attempts.
    scheduled = [
        c for c in user.cycles if c.start_date > today and c.id != current.id
    ]
    # If a future cycle already has attempts it is real history/pending play;
    # replacing it would orphan or destroy work, so require resolving it first.
    # (The same guard is repeated for the active future cycle below.)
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
        # The active cycle is itself only scheduled in the future; rescheduling
        # it preserves its identity and avoids leaving a gap.
        _reuse_empty_cycle(current, start)
        return current

    if not current.sessions and start <= today:
        # A never-played current cycle can simply move to the new start date.
        _reuse_empty_cycle(current, start)
        return current

    # Archive the current cycle the day before the new Monday, then insert a
    # fresh cycle. Numbers are per-user and unique, so skip any numbers already
    # taken by older rows (normally current.number + 1 is free).
    current.end_date = start - timedelta(days=1)
    number = current.number + 1
    existing = {c.number for c in user.cycles}
    while number in existing:
        number += 1
    return _create_cycle(user, start, number)
