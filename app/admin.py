"""Admin-only user and invite management."""

from __future__ import annotations

import secrets
from datetime import timedelta
from functools import wraps

from flask import Blueprint, abort, flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from .cycles import ensure_cycle
from .extensions import db
from .forms import CreateUserForm, InviteForm
from .models import Invite, User, utcnow

bp = Blueprint("admin", __name__, url_prefix="/admin")


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user.is_admin:
            abort(403)
        return view(*args, **kwargs)

    return wrapped


@bp.get("/")
@admin_required
def index():
    return render_template(
        "admin/index.html",
        user_count=User.query.count(),
        invite_count=Invite.query.filter(
            Invite.used_at.is_(None),
            Invite.expires_at > utcnow(),
        ).count(),
        recent_users=User.query.order_by(User.created_at.desc()).limit(8).all(),
    )


@bp.route("/users", methods=["GET", "POST"])
@admin_required
def users():
    form = CreateUserForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        username = form.username.data.strip()
        if User.query.filter_by(email=email).first():
            form.email.errors.append("That email is already registered.")
        elif User.query.filter_by(username=username).first():
            form.username.errors.append("That username is taken.")
        else:
            user = User(email=email, username=username, is_admin=form.is_admin.data)
            user.set_password(form.password.data)
            user.must_change_password = True
            db.session.add(user)
            db.session.flush()
            ensure_cycle(user)
            db.session.commit()
            flash(f"Created {user.username}. They can change the password after logging in.", "success")
            return redirect(url_for("admin.users"))

    return render_template(
        "admin/users.html",
        form=form,
        users=User.query.order_by(User.created_at.asc()).all(),
    )


@bp.post("/users/<int:user_id>/reset")
@admin_required
def reset_password(user_id: int):
    user = db.session.get(User, user_id) or abort(404)
    temp = secrets.token_urlsafe(9)
    user.set_password(temp)
    user.must_change_password = True
    db.session.commit()
    flash(
        f"Temporary password for {user.username}: {temp}",
        "credential",
    )
    return redirect(url_for("admin.users"))


@bp.post("/users/<int:user_id>/toggle-admin")
@admin_required
def toggle_admin(user_id: int):
    user = db.session.get(User, user_id) or abort(404)
    if user.id == current_user.id:
        flash("You cannot change your own admin flag.", "error")
        return redirect(url_for("admin.users"))
    user.is_admin = not user.is_admin
    db.session.commit()
    flash(f"{user.username} is {'now an admin' if user.is_admin else 'no longer an admin'}.", "info")
    return redirect(url_for("admin.users"))


@bp.post("/users/<int:user_id>/delete")
@admin_required
def delete_user(user_id: int):
    user = db.session.get(User, user_id) or abort(404)
    if user.id == current_user.id:
        flash("You cannot delete your own account.", "error")
        return redirect(url_for("admin.users"))
    db.session.delete(user)
    db.session.commit()
    flash(f"Deleted {user.username}.", "info")
    return redirect(url_for("admin.users"))


@bp.route("/invites", methods=["GET", "POST"])
@admin_required
def invites():
    form = InviteForm()
    if form.validate_on_submit():
        invite = Invite(
            token=secrets.token_urlsafe(24),
            email=(form.email.data or "").strip().lower() or None,
            created_by_id=current_user.id,
            expires_at=utcnow() + timedelta(days=form.days.data),
        )
        db.session.add(invite)
        db.session.commit()
        flash("Invite created. Copy the link below and send it along.", "success")
        return redirect(url_for("admin.invites"))

    invite_list = Invite.query.order_by(Invite.created_at.desc()).all()
    return render_template("admin/invites.html", form=form, invites=invite_list)


@bp.post("/invites/<int:invite_id>/delete")
@admin_required
def delete_invite(invite_id: int):
    invite = db.session.get(Invite, invite_id) or abort(404)
    db.session.delete(invite)
    db.session.commit()
    flash("Invite removed.", "info")
    return redirect(url_for("admin.invites"))
