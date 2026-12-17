"""Database models.

SQLite is the reference database and stores naive UTC timestamps; ``utcnow``
centralises that convention so date comparisons never mix aware/naive values.
User-facing "today" is derived separately with ``user_today`` in the player's
chosen timezone. JSON columns hold rich, immutable-ish attempt/calendar data,
while denormalised columns (for example ``darts_thrown``) keep aggregates fast.
"""

from __future__ import annotations

import secrets
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask_login import UserMixin
from sqlalchemy import Index, UniqueConstraint
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db
from .games import PROGRAM_SEQUENCE


def utcnow() -> datetime:
    """Naive UTC timestamp.

    SQLite does not preserve timezone information, so the whole app stores
    naive UTC values to keep comparisons consistent on the way back out.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_session_token() -> str:
    """Random authentication identity, independent of the reusable row ID.

    Stored in ``users.session_token`` and returned by ``User.get_id`` so a
    deleted account's cookie cannot attach to a later row that reuses its
    integer primary key. Changing/resetting a password rotates this token,
    invalidating every existing browser session for that account.
    """
    return secrets.token_urlsafe(32)


def user_today(user: "User | None", now: datetime | None = None) -> date:
    """Today's date in the user's own timezone (UTC when unset/unknown).

    ``now`` is injectable for tests; a naive datetime is treated as UTC so
    callers can pass ``utcnow()`` without producing a comparison error. Stored
    timezone names are validated on change, but an unknown/legacy value falls
    back to UTC rather than failing a page render.
    """
    if user is None:
        return date.today()
    try:
        tz = ZoneInfo(user.timezone or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("UTC")
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(tz).date()


class User(UserMixin, db.Model):
    """A player account and their personal preferences.

    Emails are stored lowercased and usernames are checked case-insensitively
    in Python (SQLite's unique index is case-sensitive). Temporary-password
    accounts carry ``must_change_password`` and are confined to the password
    change/logout/static routes by ``_register_auth_guard``.
    """

    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    # Opaque Flask-Login identity; secret-ish and rotated on password change.
    session_token = db.Column(
        db.String(64), unique=True, index=True, nullable=False,
        default=new_session_token,
    )
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, default=False, nullable=False)
    # True for admin-created/reset accounts until the player replaces the temp
    # password; also true for a seeded first-run admin.
    must_change_password = db.Column(db.Boolean, default=False, nullable=False)
    # Enables the optional per-attempt dart-set picker/breakdowns; requires at
    # least one DartSet row before it can be turned on.
    dart_sets_enabled = db.Column(db.Boolean, default=False, nullable=False)
    theme = db.Column(db.String(20), default="dracula", nullable=False)
    # Database column is named "timezone" for readability in exports, while the
    # ORM property exposes ``User.timezone`` without clashing with the concept.
    timezone_name = db.Column(
        "timezone", db.String(64), default="UTC", nullable=False
    )
    # JSON mapping {"<out score>": <route index>}; only non-default routes are
    # stored, so absence means "use the chart's default checkout route".
    outchart_routes = db.Column(db.JSON, default=dict, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)
    last_login_at = db.Column(db.DateTime(timezone=True))

    # Deleting a player removes all of their data; the FKs also use SQLite
    # ON DELETE CASCADE, but ORM-level cascades keep session deletes consistent.
    cycles = db.relationship(
        "ChallengeCycle",
        back_populates="user",
        cascade="all, delete-orphan",
        order_by="ChallengeCycle.number",
    )
    play_sessions = db.relationship(
        "PlaySession",
        back_populates="user",
        cascade="all, delete-orphan",
        order_by="PlaySession.played_at.desc()",
    )
    dart_sets = db.relationship(
        "DartSet",
        back_populates="user",
        cascade="all, delete-orphan",
    )

    # -- authentication helpers ------------------------------------------
    def get_id(self) -> str:
        """Return a non-reusable identity for Flask-Login cookies.

        Using the integer primary key here let a deleted user's session become
        valid again when SQLite reused that ID. Rotating this token also gives
        password changes and administrative resets a reliable revocation hook.
        """
        return self.session_token

    def rotate_session_token(self) -> None:
        self.session_token = new_session_token()

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)
        self.rotate_session_token()

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def timezone(self) -> str:
        return self.timezone_name or "UTC"

    @timezone.setter
    def timezone(self, value: str) -> None:
        self.timezone_name = value

    def cycle_on(self, day: date | None = None) -> "ChallengeCycle | None":
        """The cycle covering a date; latest start wins if ranges overlap.

        If no archived/current range matches (for example before a scheduled
        future cycle, or in legacy data), fall back to the latest cycle rather
        than returning ``None``; ``ensure_cycle`` is responsible for actually
        rolling the calendar forward.
        """
        day = day or user_today(self)
        matches = [
            c
            for c in self.cycles
            if c.start_date <= day and (c.end_date is None or c.end_date >= day)
        ]
        if matches:
            return max(matches, key=lambda c: (c.start_date, c.number))
        if self.cycles:
            return max(self.cycles, key=lambda c: (c.start_date, c.number))
        return None

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<User {self.username!r}>"


def username_taken(username: str, *, exclude_id: int | None = None) -> bool:
    """Case-insensitive username lookup, including non-ASCII variants.

    The database's unique index is case-sensitive and SQLite's lower() only
    folds ASCII, so uniqueness is enforced here in Python. User counts are
    small, and this keeps "Émile"/"émile" apart as well as "Bob"/"bob".
    """
    target = username.strip().casefold()
    query = User.query
    if exclude_id is not None:
        query = query.filter(User.id != exclude_id)
    return any(user.username.casefold() == target for user in query.all())


class ChallengeCycle(db.Model):
    """One 24-week challenge run for a user.

    A cycle snapshots its game order in ``program_sequence`` so later changes
    to the global program cannot rewrite a player's past/future week mapping.
    Archived cycles keep their attempts (and their ``end_date``) for history,
    while the active cycle has ``end_date`` unset until it is replaced/rolled.
    """

    __tablename__ = "challenge_cycles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    number = db.Column(db.Integer, nullable=False, default=1)
    start_date = db.Column(db.Date, nullable=False)
    # Inclusive last day of an archived/rolled cycle; NULL while active.
    end_date = db.Column(db.Date)
    program_sequence = db.Column(
        db.JSON, nullable=False, default=lambda: list(PROGRAM_SEQUENCE)
    )
    # Set on the first saved challenge attempt; before that week 1 may slide.
    program_started_at = db.Column(db.Date)
    # Optional per-week Monday overrides (week_dates[0] == week 1's Monday).
    # Materialised when the calendar is paused/resumed after a missed week.
    week_dates = db.Column(db.JSON)
    # Week numbers the player chose to skip; these score 0 and stay locked.
    skipped_weeks = db.Column(db.JSON, nullable=False, default=list)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)

    user = db.relationship("User", back_populates="cycles")
    sessions = db.relationship(
        "PlaySession",
        back_populates="cycle",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        db.UniqueConstraint("user_id", "number", name="uq_cycle_user_number"),
    )

    @property
    def scheduled_end(self) -> date:
        """The Sunday that closes a full 24-week cycle."""
        return self.week_end(24)

    @property
    def status(self) -> str:
        """One of ``scheduled``, ``current`` or ``complete`` for templates."""
        today = user_today(self.user)
        if self.start_date > today:
            return "scheduled"
        if self.end_date is not None and self.end_date < today:
            return "complete"
        return "current"

    def dates(self) -> list[date]:
        """Monday of each of the 24 weeks, respecting any pause overrides.

        ``week_dates`` is written as ISO strings in JSON and may be stale or
        malformed after manual edits, so only a complete 24-entry calendar is
        trusted; otherwise fall back to the regular weekly cadence from
        ``start_date``.
        """
        if self.week_dates:
            parsed = [date.fromisoformat(str(value)) for value in self.week_dates]
            if len(parsed) == 24:
                return parsed
        return [self.start_date + timedelta(weeks=index) for index in range(24)]

    def week_start(self, week: int) -> date:
        """Monday of a 1-based week number (callers validate the range)."""
        return self.dates()[week - 1]

    def week_end(self, week: int) -> date:
        """Sunday of a 1-based week number (inclusive)."""
        return self.week_start(week) + timedelta(days=6)

    def week_for(self, day: date) -> int:
        """Map a calendar date to its 1-based week, clamping to 1..24.

        Dates before the first week map to week 1 and dates after the last
        Monday stay in week 24; callers only care about the active cycle's
        current week, and this avoids out-of-range indexes during rollover.
        """
        starts = self.dates()
        if day < starts[0]:
            return 1
        current = 1
        for index, start in enumerate(starts, start=1):
            if day >= start:
                current = index
            else:
                break
        return current

    def sequence(self) -> list[str]:
        """Return a mutable copy of the slug order snapshotted by this cycle."""
        return list(self.program_sequence or PROGRAM_SEQUENCE)

    def date_range(self) -> str:
        """Human-readable inclusive date range for the cycle summary."""
        end = self.end_date or self.scheduled_end
        return f"{self.week_start(1):%d %b %Y} – {end:%d %b %Y}"

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Cycle u{self.user_id} #{self.number} {self.start_date}>"


class DartSet(db.Model):
    """A player's darts, e.g. "Target 22g".

    Sets are strictly per-player. Attempts snapshot the name at save time:
    deleting a set leaves that snapshot untouched, while renaming a set
    updates its stored attempt names to keep history coherent.
    """

    __tablename__ = "dart_sets"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name = db.Column(db.String(80), nullable=False)
    # Optional weight in grams; NULL means unspecified and renders as blank.
    weight_grams = db.Column(db.Float)
    is_default = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)

    user = db.relationship("User", back_populates="dart_sets")

    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_dart_set_user_name"),
    )

    @property
    def label(self) -> str:
        """Picker label, including weight when present (``:g`` trims .0)."""
        if self.weight_grams:
            return f"{self.name} · {self.weight_grams:g}g"
        return self.name

    @property
    def weight_display(self) -> str:
        """Weight formatted without a trailing '.0' ('' when unset)."""
        if self.weight_grams is None:
            return ""
        return f"{self.weight_grams:g}"

    def __repr__(self) -> str:  # pragma: no cover
        return f"<DartSet {self.name!r}>"


class PlaySession(db.Model):
    """One completed attempt, either in the challenge or a bonus game.

    Rows are append-only from the app's perspective: there is no edit endpoint,
    and attempts are deleted/re-entered if a mistake was saved. ``visits`` is
    the raw normalised input (choice integers for count games, dart lists for
    dart games) used by specialised stats; most views read the denormalised
    summary columns instead to avoid parsing JSON.
    """

    __tablename__ = "play_sessions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # Bonus attempts leave cycle_id/week_index NULL; challenge attempts link to
    # the cycle and week active when they were played.
    cycle_id = db.Column(
        db.Integer,
        db.ForeignKey("challenge_cycles.id", ondelete="CASCADE"),
        nullable=True,
    )
    week_index = db.Column(db.Integer)
    game_slug = db.Column(db.String(64), nullable=False)
    mode = db.Column(db.String(16), nullable=False, default="challenge")
    variant = db.Column(db.String(32), nullable=False, default="")
    dart_set_id = db.Column(
        db.Integer,
        db.ForeignKey("dart_sets.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Snapshot of the set name at save time; survives set deletion/rename
    # (rename updates it for existing rows, delete leaves it in place).
    dart_set_name = db.Column(db.String(80), nullable=False, default="")
    # Local calendar date in the player's timezone, not a UTC timestamp.
    played_at = db.Column(db.Date, default=date.today, nullable=False)
    points = db.Column(db.Integer, nullable=False, default=0)
    secondary = db.Column(db.Integer, nullable=False, default=0)
    ended_reason = db.Column(db.String(32), nullable=False, default="complete")
    visits = db.Column(db.JSON, nullable=False, default=list)
    # Stamped at save time so aggregates never need to load the dart lists.
    darts_thrown = db.Column(db.Integer)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)

    user = db.relationship("User", back_populates="play_sessions")
    cycle = db.relationship("ChallengeCycle", back_populates="sessions")
    dart_set = db.relationship("DartSet")

    # These composite indexes cover the main filters: cycle pages, game
    # cards/stats, history mode/date ordering and per-game variant rollups.
    __table_args__ = (
        Index("ix_play_sessions_user_cycle", "user_id", "cycle_id"),
        Index("ix_play_sessions_user_game", "user_id", "game_slug"),
        Index("ix_play_sessions_user_mode_played", "user_id", "mode", "played_at"),
        Index("ix_play_sessions_user_game_variant", "user_id", "game_slug", "variant"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<PlaySession u{self.user_id} {self.mode} {self.game_slug} {self.points}pts>"


class LoginAttempt(db.Model):
    """A failed login used by the shared, multi-worker throttle.

    ``key`` is ``"<client-address>|<normalised-email>"`` and ``attempted_at``
    is Unix epoch seconds (a float) so pruning by age is a simple numeric
    comparison across processes. Rows older than the throttle window are
    trimmed whenever a new attempt is recorded in ``app.auth``.
    """

    __tablename__ = "login_attempts"

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(320), nullable=False)
    attempted_at = db.Column(db.Float, nullable=False)

    __table_args__ = (
        Index("ix_login_attempts_key_time", "key", "attempted_at"),
        Index("ix_login_attempts_time", "attempted_at"),
    )


class Invite(db.Model):
    """A one-time account invitation created by an admin."""

    __tablename__ = "invites"

    id = db.Column(db.Integer, primary_key=True)
    token = db.Column(db.String(64), unique=True, nullable=False, index=True)
    email = db.Column(db.String(255))
    created_by_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL")
    )
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    used_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)

    @property
    def is_valid(self) -> bool:
        """A link can be used once and only before its expiry timestamp."""
        return self.used_at is None and self.expires_at > utcnow()
