"""Authentication: login, logout, invites and password changes."""

from __future__ import annotations

import threading
import time

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from .cycles import ensure_cycle, next_monday, reset_cycle
from .extensions import db
from .forms import (
    ChangePasswordForm,
    DartSetForm,
    LoginForm,
    ResetChallengeForm,
    SetPasswordForm,
)
from .models import DartSet, Invite, PlaySession, User, utcnow
from .themes import THEME_BY_SLUG

bp = Blueprint("auth", __name__)

# Very small in-process login throttle. Good enough for a household server;
# put a reverse proxy rate limit in front for anything public.
_ATTEMPTS: dict[str, list[float]] = {}
_ATTEMPT_LOCK = threading.Lock()
_WINDOW_SECONDS = 300
_MAX_ATTEMPTS = 12


def _throttled(key: str) -> bool:
    now = time.time()
    with _ATTEMPT_LOCK:
        history = [t for t in _ATTEMPTS.get(key, []) if now - t < _WINDOW_SECONDS]
        _ATTEMPTS[key] = history
        return len(history) >= _MAX_ATTEMPTS


def _record_attempt(key: str) -> None:
    now = time.time()
    with _ATTEMPT_LOCK:
        _ATTEMPTS.setdefault(key, []).append(now)


def _clear_attempts(key: str) -> None:
    with _ATTEMPT_LOCK:
        _ATTEMPTS.pop(key, None)


def _safe_next(target: str | None) -> str | None:
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return None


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
        key = request.remote_addr or "unknown"
        if _throttled(key):
            flash("Too many attempts. Please wait a few minutes.", "error")
            return render_template("login.html", form=form), 429

        email = form.email.data.strip().lower()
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
        email = form.email.data.strip().lower()
        username = form.username.data.strip()

        if User.query.filter_by(email=email).first():
            form.email.errors.append("An account with that email already exists.")
        elif User.query.filter_by(username=username).first():
            form.username.errors.append("That username is taken.")
        else:
            user = User(email=email, username=username)
            user.set_password(form.password.data)
            db.session.add(user)
            db.session.flush()

            invite.used_at = utcnow()
            ensure_cycle(user)
            db.session.commit()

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
            db.session.commit()
            flash("Password updated.", "success")
            return redirect(url_for("main.home"))

    reset_form = ResetChallengeForm()
    reset_form.start_date.data = reset_form.start_date.data or next_monday()
    cycle = current_user.cycle_on()
    return render_template(
        "change_password.html",
        form=form,
        reset_form=reset_form,
        cycle=cycle,
        dart_form=DartSetForm(),
        dart_sets=_ordered_dart_sets(current_user),
    )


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
