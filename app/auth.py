"""Authentication: login, logout, invites and password changes."""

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
    cutoff = time.time() - _WINDOW_SECONDS
    return (
        LoginAttempt.query.filter(
            LoginAttempt.key == key,
            LoginAttempt.attempted_at >= cutoff,
        ).count()
        >= _MAX_ATTEMPTS
    )


def _record_attempt(key: str) -> None:
    now = time.time()
    LoginAttempt.query.filter(
        LoginAttempt.attempted_at < now - _WINDOW_SECONDS
    ).delete(synchronize_session=False)
    db.session.add(LoginAttempt(key=key, attempted_at=now))
    db.session.commit()


def _clear_attempts(key: str) -> None:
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
    return sorted(user.dart_sets, key=lambda item: (not item.is_default, item.name.lower()))


def _owned_dart_set(set_id: int) -> DartSet | None:
    dart_set = db.session.get(DartSet, set_id)
    if dart_set is None or dart_set.user_id != current_user.id:
        return None
    return dart_set


def _ensure_default_dart_set(user: User) -> None:
    """Keep exactly one default while any sets remain."""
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
    return redirect(url_for("auth.change_password") + "#dart-sets")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.home"))

    form = LoginForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        key = f"{request.remote_addr or 'unknown'}|{email}"
        if _throttled(key):
            flash("Too many attempts. Please wait a few minutes.", "error")
            return render_template("login.html", form=form), 429

        user = User.query.filter_by(email=email).first()
        if user and user.check_password(form.password.data):
            _clear_attempts(key)
            login_user(user, remember=form.remember.data)
            user.last_login_at = utcnow()
            if user.cycle_on() is None:
                ensure_cycle(user)
            db.session.commit()
            return redirect(_safe_next(request.args.get("next")) or url_for("main.home"))

        _record_attempt(key)
        flash("Email or password is incorrect.", "error")

    return render_template("login.html", form=form)


@bp.post("/logout")
@login_required
def logout():
    logout_user()
    flash("You are logged out.", "info")
    return redirect(url_for("auth.login"))


@bp.route("/invite/<token>", methods=["GET", "POST"])
def accept_invite(token: str):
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
                db.session.rollback()
                form.username.errors.append(
                    "That email or username is already registered. Please try again."
                )
            else:
                login_user(user)
                user.last_login_at = utcnow()
                db.session.commit()
                flash(f"Welcome, {user.username}.", "success")
                return redirect(url_for("main.home"))

    return render_template("invite.html", invite=invite, form=form, invalid_message=None)


@bp.route("/account/password", methods=["GET", "POST"])
@login_required
def change_password():
    form = ChangePasswordForm()
    if form.validate_on_submit():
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

    reset_form = ResetChallengeForm()
    reset_form.start_date.data = reset_form.start_date.data or next_monday(
        user_today(current_user)
    )
    cycle = current_user.cycle_on()
    try:
        tz_now = datetime.now(ZoneInfo(current_user.timezone or "UTC"))
    except (ZoneInfoNotFoundError, ValueError):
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
    form = DartSetForm()
    if not form.validate_on_submit():
        for errors in form.errors.values():
            for error in errors:
                flash(error, "error")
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
    # Keep history coherent when a set is renamed.
    PlaySession.query.filter_by(
        user_id=current_user.id, dart_set_id=dart_set.id
    ).update({"dart_set_name": name}, synchronize_session=False)
    db.session.commit()
    flash("Dart set updated.", "success")
    return _account_redirect()


@bp.post("/account/darts/<int:set_id>/default")
@login_required
def default_dart_set(set_id: int):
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
    dart_set = _owned_dart_set(set_id)
    if dart_set is None:
        flash("Dart set not found.", "error")
        return _account_redirect()
    name = dart_set.name
    db.session.delete(dart_set)
    db.session.flush()
    _ensure_default_dart_set(current_user)
    db.session.commit()
    flash(f"Deleted {name}. Historic attempts keep the name.", "info")
    return _account_redirect()


@bp.post("/account/darts/toggle")
@login_required
def toggle_dart_sets():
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
    form = ResetChallengeForm()
    if not form.validate_on_submit():
        for errors in form.errors.values():
            for error in errors:
                flash(error, "error")
        return redirect(url_for("auth.change_password"))

    try:
        cycle = reset_cycle(current_user, form.start_date.data)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("auth.change_password"))

    db.session.commit()
    flash(
        "New challenge started. Week 1 begins "
        f"{cycle.start_date:%a %d %b %Y}.",
        "success",
    )
    return redirect(url_for("main.home"))
