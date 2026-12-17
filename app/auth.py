"""Authentication: login, logout, invites and password changes.

Covers the player account lifecycle plus the account-settings POST handlers
(profile, timezone, theme, dart sets, challenge reset). Security-sensitive
behaviour is intentional and documented at each handler:

* Login failures are throttled in the database so every Gunicorn worker shares
  the same counter, keyed by client address plus normalised email.
* Password changes/resets rotate ``User.session_token`` to revoke other sessions.
* Incoming invite tokens are claimed atomically so concurrent POSTs cannot
  create two accounts from one invitation.
* All state-changing routes are POSTs protected by Flask-WTF CSRF (forms) or
  the global CSRFProtect, with ownership checks on user-owned rows.
"""

from __future__ import annotations

import time
from datetime import datetime
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from .cycles import ensure_cycle, next_monday, reset_cycle
from .extensions import db
from .forms import (
    ChangePasswordForm,
    DartSetForm,
    LoginForm,
    ResetChallengeForm,
    SetPasswordForm,
)
from .models import (
    DartSet,
    Invite,
    LoginAttempt,
    PlaySession,
    User,
    username_taken,
    user_today,
    utcnow,
)
from .themes import THEME_BY_SLUG

bp = Blueprint("auth", __name__)

# Database-backed so every Gunicorn worker enforces the same limit. Rows are
# scoped to both client address and normalised email to avoid one shared-IP
# user locking every other account out.
_WINDOW_SECONDS = 300
_MAX_ATTEMPTS = 12


def _throttled(key: str) -> bool:
    """True when ``key`` has accumulated the max recent failed logins.

    Uses a rolling window measured from the current epoch; login checks this
    before verifying the password so repeated attempts are cheap to reject.
    """
    cutoff = time.time() - _WINDOW_SECONDS
    return (
        LoginAttempt.query.filter(
            LoginAttempt.key == key,
            LoginAttempt.attempted_at >= cutoff,
        ).count()
        >= _MAX_ATTEMPTS
    )


def _record_attempt(key: str) -> None:
    """Persist a failed login and prune expired throttle rows.

    Deleting old rows globally keeps the table bounded without a background
    job; ``synchronize_session=False`` is safe because no loaded objects are
    reused after this point. Committing here also ensures the failure survives
    even though the request ends with a rendered error page.
    """
    now = time.time()
    LoginAttempt.query.filter(
        LoginAttempt.attempted_at < now - _WINDOW_SECONDS
    ).delete(synchronize_session=False)
    db.session.add(LoginAttempt(key=key, attempted_at=now))
    db.session.commit()


def _clear_attempts(key: str) -> None:
    """Remove throttle rows after a successful login for this key."""
    LoginAttempt.query.filter_by(key=key).delete(synchronize_session=False)


def _safe_next(target: str | None) -> str | None:
    """Allow only a single-slash internal relative path as a post-login target.

    ``urlsplit`` treats ``//host`` as a netloc, but a value such as
    ``/\\evil.com`` has no netloc yet browsers normalize the backslash to a
    slash and still leave the site, so backslashes and control characters are
    rejected outright. Encoded variants are checked after decoding.
    """
    if not target or not target.startswith("/"):
        return None
    if "\\" in target or any(ord(char) < 32 or ord(char) == 127 for char in target):
        return None
    parsed = urlsplit(target)
    if parsed.scheme or parsed.netloc or not parsed.path.startswith("/"):
        return None
    decoded = unquote(parsed.path)
    if decoded.startswith("//") or "\\" in decoded:
        return None
    return target


def _ordered_dart_sets(user: User) -> list[DartSet]:
    """Default set first, then remaining sets alphabetically for the picker."""
    return sorted(user.dart_sets, key=lambda item: (not item.is_default, item.name.lower()))


def _owned_dart_set(set_id: int) -> DartSet | None:
    """Look up a dart set only if it belongs to the logged-in player.

    Returns ``None`` for both missing and foreign IDs so routes can show the
    same not-found flash without leaking whether another user's row exists.
    """
    dart_set = db.session.get(DartSet, set_id)
    if dart_set is None or dart_set.user_id != current_user.id:
        return None
    return dart_set


def _ensure_default_dart_set(user: User) -> None:
    """Keep exactly one default while any sets remain.

    Called after add/delete. If multiple defaults somehow exist (legacy/manual
    edits), the first alphabetically stays default and the rest are cleared;
    if none exists, the first set is promoted. Removing the last set disables
    dart-set tracking on the user. The caller commits.
    """
    sets = DartSet.query.filter_by(user_id=user.id).order_by(DartSet.name).all()
    defaults = [item for item in sets if item.is_default]
    if not sets:
        user.dart_sets_enabled = False
        return
    if len(defaults) > 1:
        for item in defaults[1:]:
            item.is_default = False
    elif not defaults:
        sets[0].is_default = True


def _account_redirect():
    """Return to the account/settings page's dart-set section."""
    return redirect(url_for("auth.change_password") + "#dart-sets")


def _flash_form_errors(form) -> None:
    """Flatten WTForms field errors into flash messages for redirect flows."""
    for errors in form.errors.values():
        for error in errors:
            flash(error, "error")


@bp.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate with email/password, honouring DB-backed throttling."""
    if current_user.is_authenticated:
        return redirect(url_for("main.home"))

    form = LoginForm()
    if form.validate_on_submit():
        # Emails are stored lowercase; the throttle key separates by client
        # address and email so one shared office IP cannot lock every account.
        email = form.email.data.strip().lower()
        key = f"{request.remote_addr or 'unknown'}|{email}"
        if _throttled(key):
            flash("Too many attempts. Please wait a few minutes.", "error")
            return render_template("login.html", form=form), 429

        # Check the password hash only when the account exists, but always
        # show the same generic error for unknown email vs wrong password.
        user = User.query.filter_by(email=email).first()
        if user and user.check_password(form.password.data):
            _clear_attempts(key)
            login_user(user, remember=form.remember.data)
            user.last_login_at = utcnow()
            # Legacy accounts might lack a cycle; create one lazily on login
            # so every authenticated session has a calendar.
            if user.cycle_on() is None:
                ensure_cycle(user)
            db.session.commit()
            # Only allow a vetted internal relative path as the post-login
            # destination; otherwise land on the dashboard.
            return redirect(_safe_next(request.args.get("next")) or url_for("main.home"))

        _record_attempt(key)
        flash("Email or password is incorrect.", "error")

    return render_template("login.html", form=form)


@bp.post("/logout")
@login_required
def logout():
    """Clear the Flask-Login session; POST+CSRF prevents forced logout."""
    logout_user()
    flash("You are logged out.", "info")
    return redirect(url_for("auth.login"))


@bp.route("/invite/<token>", methods=["GET", "POST"])
def accept_invite(token: str):
    """Render and redeem a one-time account invitation link.

    Invalid/used/expired tokens render the template with a 410 so the page can
    explain the state; valid tokens show the password/username form. Existing
    logged-in users are sent home rather than creating a second account.
    """
    invite = Invite.query.filter_by(token=token).first_or_404()

    if not invite.is_valid:
        return (
            render_template(
                "invite.html",
                invite=invite,
                form=None,
                invalid_message="This invite has already been used or has expired.",
            ),
            410,
        )

    if current_user.is_authenticated:
        return redirect(url_for("main.home"))

    form = SetPasswordForm()
    if request.method == "GET":
        if invite.email:
            form.email.data = invite.email

    if form.validate_on_submit():
        # A targeted invite determines the account email on the server; the
        # editable form value is never authoritative.
        email = (invite.email or form.email.data).strip().lower()
        username = form.username.data.strip()

        # Validate email/username uniqueness before attempting the atomic
        # claim so ordinary form errors do not consume the invite.
        if User.query.filter_by(email=email).first():
            form.email.errors.append("An account with that email already exists.")
        elif username_taken(username):
            form.username.errors.append("That username is taken.")
        else:
            now = utcnow()
            # Claim the token atomically. A concurrent acceptance sees zero
            # rows and cannot create a second account from the same invite.
            claimed = db.session.execute(
                update(Invite)
                .where(
                    Invite.id == invite.id,
                    Invite.used_at.is_(None),
                    Invite.expires_at > now,
                )
                .values(used_at=now)
                .execution_options(synchronize_session=False)
            )
            if claimed.rowcount != 1:
                db.session.rollback()
                return (
                    render_template(
                        "invite.html",
                        invite=invite,
                        form=None,
                        invalid_message=(
                            "This invite has already been used or has expired."
                        ),
                    ),
                    410,
                )

            user = User(email=email, username=username)
            user.set_password(form.password.data)
            db.session.add(user)
            invite.used_at = now
            try:
                db.session.flush()
                ensure_cycle(user)
                db.session.commit()
            except IntegrityError:
                # A concurrent registration raced our pre-checks; roll back the
                # claimed invite too so the error path leaves no partial state.
                db.session.rollback()
                form.username.errors.append(
                    "That email or username is already registered. Please try again."
                )
            else:
                # Log the new account in only after the transaction succeeds.
                login_user(user)
                user.last_login_at = utcnow()
                db.session.commit()
                flash(f"Welcome, {user.username}.", "success")
                return redirect(url_for("main.home"))

    return render_template("invite.html", invite=invite, form=form, invalid_message=None)


@bp.route("/account/password", methods=["GET", "POST"])
@login_required
def change_password():
    """Account hub: password change form plus profile/settings widgets."""
    form = ChangePasswordForm()
    if form.validate_on_submit():
        # Require the current password even though the user is logged in;
        # prevents a hijacked session from silently locking out the owner.
        if not current_user.check_password(form.current_password.data):
            form.current_password.errors.append("That password is not correct.")
        else:
            current_user.set_password(form.password.data)
            current_user.must_change_password = False
            # set_password rotates the authentication token. Refresh only this
            # browser; every other session and remember cookie stays revoked.
            login_user(current_user._get_current_object())
            db.session.commit()
            flash("Password updated.", "success")
            return redirect(url_for("main.home"))

    # The reset date defaults to the next Monday relative to the player's local
    # calendar; the template also shows a live clock seeded from their zone.
    reset_form = ResetChallengeForm()
    reset_form.start_date.data = reset_form.start_date.data or next_monday(
        user_today(current_user)
    )
    cycle = current_user.cycle_on()
    try:
        tz_now = datetime.now(ZoneInfo(current_user.timezone or "UTC"))
    except (ZoneInfoNotFoundError, ValueError):
        # Defensive fallback for legacy/unknown stored timezone names.
        from zoneinfo import ZoneInfo as _ZoneInfo

        tz_now = datetime.now(_ZoneInfo("UTC"))
    return render_template(
        "change_password.html",
        form=form,
        reset_form=reset_form,
        cycle=cycle,
        dart_form=DartSetForm(),
        dart_sets=_ordered_dart_sets(current_user),
        timezones=sorted(available_timezones()),
        tz_hour=tz_now.hour,
        tz_minute=tz_now.minute,
        tz_second=tz_now.second,
        tz_date_label=tz_now.strftime("%a %m/%d/%y"),
    )


@bp.post("/account/username")
@login_required
def change_username():
    """Update display/login username with app-level casefold uniqueness."""
    name = (request.form.get("username") or "").strip()
    if not 3 <= len(name) <= 80:
        flash("Username must be between 3 and 80 characters.", "error")
        return redirect(url_for("auth.change_password") + "#profile")

    # Uniqueness is case-insensitive (so nobody can claim a capitalisation of
    # someone else's name), but changing only your own capitalisation is fine.
    if username_taken(name, exclude_id=current_user.id):
        flash("That username is taken.", "error")
        return redirect(url_for("auth.change_password") + "#profile")

    current_user.username = name
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("That username is taken.", "error")
        return redirect(url_for("auth.change_password") + "#profile")
    flash("Username updated.", "success")
    return redirect(url_for("auth.change_password") + "#profile")


@bp.post("/account/timezone")
@login_required
def change_timezone():
    """Validate an IANA timezone name; used for local day/week boundaries."""
    name = (request.form.get("timezone") or "").strip()
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        flash("Choose a valid timezone.", "error")
        return redirect(url_for("auth.change_password") + "#timezone")
    current_user.timezone = name
    db.session.commit()
    flash("Timezone saved.", "success")
    return redirect(url_for("auth.change_password") + "#timezone")


@bp.post("/account/theme")
@login_required
def set_theme():
    """Persist a known theme slug; invalid values fall back with a flash."""
    slug = (request.form.get("theme") or "").strip().lower()
    if slug not in THEME_BY_SLUG:
        flash("Choose a valid theme.", "error")
        return _account_redirect()
    current_user.theme = slug
    db.session.commit()
    flash("Theme saved.", "success")
    return _account_redirect()


@bp.post("/account/darts")
@login_required
def add_dart_set():
    """Add a dart set and promote it to default when it is the first one."""
    form = DartSetForm()
    if not form.validate_on_submit():
        _flash_form_errors(form)
        return _account_redirect()

    name = form.name.data.strip()
    if DartSet.query.filter_by(user_id=current_user.id, name=name).first():
        flash("You already have a dart set with that name.", "error")
        return _account_redirect()

    dart_set = DartSet(
        name=name,
        weight_grams=form.weight_grams.data,
        user_id=current_user.id,
    )
    current_user.dart_sets.append(dart_set)
    db.session.flush()
    _ensure_default_dart_set(current_user)
    db.session.commit()
    flash(f"Added {name}.", "success")
    return _account_redirect()


@bp.post("/account/darts/<int:set_id>/edit")
@login_required
def edit_dart_set(set_id: int):
    """Edit a dart set's name/weight and keep attempt-name history coherent."""
    dart_set = _owned_dart_set(set_id)
    if dart_set is None:
        flash("Dart set not found.", "error")
        return _account_redirect()

    name = (request.form.get("name") or "").strip()
    weight_raw = (request.form.get("weight_grams") or "").strip()
    if not name or len(name) > 80:
        flash("Give the dart set a name of up to 80 characters.", "error")
        return _account_redirect()

    weight = None
    if weight_raw:
        try:
            weight = float(weight_raw)
        except ValueError:
            flash("Weight must be a number between 1 and 48 grams.", "error")
            return _account_redirect()
        if not 1 <= weight <= 48:
            flash("Weight must be between 1 and 48 grams.", "error")
            return _account_redirect()

    clash = DartSet.query.filter(
        DartSet.user_id == current_user.id,
        DartSet.name == name,
        DartSet.id != dart_set.id,
    ).first()
    if clash:
        flash("You already have a dart set with that name.", "error")
        return _account_redirect()

    dart_set.name = name
    dart_set.weight_grams = weight
    # Attempts store the set name at save time (deleting a set keeps old names),
    # but renaming should update existing rows so history shows the current name
    # for a set that still exists. Bulk update avoids loading every attempt.
    PlaySession.query.filter_by(
        user_id=current_user.id, dart_set_id=dart_set.id
    ).update({"dart_set_name": name}, synchronize_session=False)
    db.session.commit()
    flash("Dart set updated.", "success")
    return _account_redirect()


@bp.post("/account/darts/<int:set_id>/default")
@login_required
def default_dart_set(set_id: int):
    """Make one owned set the preselected default for future attempts."""
    dart_set = _owned_dart_set(set_id)
    if dart_set is None:
        flash("Dart set not found.", "error")
        return _account_redirect()
    for item in current_user.dart_sets:
        item.is_default = item.id == dart_set.id
    db.session.commit()
    flash(f"{dart_set.name} is now your default.", "success")
    return _account_redirect()


@bp.post("/account/darts/<int:set_id>/delete")
@login_required
def delete_dart_set(set_id: int):
    """Delete a set; historical attempts retain their snapshot name."""
    dart_set = _owned_dart_set(set_id)
    if dart_set is None:
        flash("Dart set not found.", "error")
        return _account_redirect()
    name = dart_set.name
    db.session.delete(dart_set)
    # Flush first so the default-set check sees the remaining rows (and the FK
    # SET NULL action has applied); then ensure one default remains if needed.
    db.session.flush()
    _ensure_default_dart_set(current_user)
    db.session.commit()
    flash(f"Deleted {name}. Historic attempts keep the name.", "info")
    return _account_redirect()


@bp.post("/account/darts/toggle")
@login_required
def toggle_dart_sets():
    """Enable/disable the score pad's optional dart-set picker."""
    wants_on = (request.form.get("enabled") or "").strip() == "1"
    if wants_on and not current_user.dart_sets:
        flash("Add at least one dart set before turning this on.", "error")
        return _account_redirect()
    current_user.dart_sets_enabled = wants_on
    db.session.commit()
    flash(
        "Dart sets will show on the score pad."
        if wants_on
        else "Dart sets are hidden from the score pad.",
        "success",
    )
    return _account_redirect()


@bp.post("/account/challenge")
@login_required
def reset_challenge():
    """Validate a requested start date and start/archive the challenge cycle."""
    form = ResetChallengeForm()
    if not form.validate_on_submit():
        _flash_form_errors(form)
        return redirect(url_for("auth.change_password"))

    try:
        cycle = reset_cycle(current_user, form.start_date.data)
    except ValueError as exc:
        # reset_cycle raises user-readable reasons (start date too early or a
        # scheduled cycle that already contains attempts).
        flash(str(exc), "error")
        return redirect(url_for("auth.change_password"))

    db.session.commit()
    flash(
        "New challenge started. Week 1 begins "
        f"{cycle.start_date:%a %d %b %Y}.",
        "success",
    )
    return redirect(url_for("main.home"))
