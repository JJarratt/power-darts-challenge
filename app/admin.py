"""Admin-only user and invite management.

All routes require an authenticated admin (checked by ``admin_required``) and
state-changing endpoints are POSTs protected by the global CSRF check. The
database export intentionally omits secrets (password hashes, session tokens,
invite tokens and the login-throttle table) while including player emails and
play history, so treat the resulting archive as sensitive data.
"""

from __future__ import annotations

import csv
import io
import json
import secrets
import zipfile
from datetime import date, datetime, timedelta, timezone
from functools import wraps

from flask import Blueprint, Response, abort, flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from .cycles import ensure_cycle
from .extensions import db
from .forms import CreateUserForm, InviteForm
from .models import (
    ChallengeCycle,
    DartSet,
    Invite,
    PlaySession,
    User,
    username_taken,
    utcnow,
)

bp = Blueprint("admin", __name__, url_prefix="/admin")


def admin_required(view):
    """Require login and the admin flag; preserve endpoint metadata via wraps.

    ``login_required`` runs first so anonymous requests follow the normal
    login redirect; authenticated non-admins get a 403 rather than a 404.
    """
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user.is_admin:
            abort(403)
        return view(*args, **kwargs)

    return wrapped


def _export_value(value):
    """Serialise a database value safely for a spreadsheet CSV cell.

    Handles model column values: ``None`` becomes blank, booleans become
    lowercase text, dates/datetimes ISO strings and dict/list JSON text. Strings
    starting with a spreadsheet formula marker (``= + - @``) are prefixed with
    an apostrophe so Excel/Sheets cannot execute user-controlled usernames or
    dart-set names as formulas. Plain numeric values stay numeric.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    else:
        value = str(value)
    # Guard spreadsheet applications against formula interpretation of
    # user-controlled string values (usernames, dart set names, etc.).
    if value.startswith(("=", "+", "-", "@")):
        value = "'" + value
    return value


def _csv_bytes(columns: tuple[str, ...], records: list) -> bytes:
    """Render ORM rows to CSV bytes with a UTF-8 BOM for spreadsheet apps.

    ``columns`` is an explicit allow-list (not ``__table__``) so new internal
    columns are never exported accidentally; attributes are read with
    ``getattr`` and serialised through ``_export_value``. ``newline=""`` keeps
    the csv module's line endings consistent, and the BOM makes Excel detect
    UTF-8 when opening the archive's files directly.
    """
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    for record in records:
        writer.writerow(
            {column: _export_value(getattr(record, column)) for column in columns}
        )
    return buffer.getvalue().encode("utf-8-sig")


@bp.post("/export/database")
@admin_required
def export_database():
    """Build a ZIP of per-table CSVs plus a manifest for archival/inspection.

    Each table export lists only safe/meaningful columns; password hashes and
    session tokens (users) and invite tokens are deliberately omitted, and the
    login-throttle table is excluded entirely. Rows are ordered by ID for
    deterministic output. The archive is generated in memory and returned as
    a no-store attachment; this is not a restore-ready SQLite backup.
    """
    exports = [
        (
            "users.csv",
            (
                "id",
                "username",
                "email",
                "is_admin",
                "must_change_password",
                "dart_sets_enabled",
                "theme",
                "timezone",
                "outchart_routes",
                "created_at",
                "last_login_at",
            ),
            User.query.order_by(User.id).all(),
        ),
        (
            "challenge_cycles.csv",
            (
                "id",
                "user_id",
                "number",
                "start_date",
                "end_date",
                "program_sequence",
                "program_started_at",
                "week_dates",
                "skipped_weeks",
                "created_at",
            ),
            ChallengeCycle.query.order_by(ChallengeCycle.id).all(),
        ),
        (
            "dart_sets.csv",
            ("id", "user_id", "name", "weight_grams", "is_default", "created_at"),
            DartSet.query.order_by(DartSet.id).all(),
        ),
        (
            "play_sessions.csv",
            (
                "id",
                "user_id",
                "cycle_id",
                "week_index",
                "game_slug",
                "mode",
                "variant",
                "dart_set_id",
                "dart_set_name",
                "played_at",
                "points",
                "secondary",
                "ended_reason",
                "visits",
                "darts_thrown",
                "created_at",
            ),
            PlaySession.query.order_by(PlaySession.id).all(),
        ),
        (
            "invites.csv",
            (
                "id",
                "email",
                "created_by_id",
                "expires_at",
                "used_at",
                "created_at",
            ),
            Invite.query.order_by(Invite.id).all(),
        ),
    ]

    # Timestamp the archive and manifest from one instant so filenames/notes
    # agree. Build all CSV payloads first so row counts can go in the manifest.
    generated = datetime.now(timezone.utc)
    files: list[tuple[str, bytes]] = []
    counts: list[tuple[str, int]] = []
    for filename, columns, records in exports:
        files.append((filename, _csv_bytes(columns, records)))
        counts.append((filename, len(records)))

    manifest_lines = [
        "Power Darts Challenge database export",
        f"Generated: {generated.isoformat()}",
        "",
        "CSV files and row counts:",
        *(f"- {filename}: {count} row(s)" for filename, count in counts),
        "",
        "Excluded data:",
        "- Password hashes and session tokens",
        "- Invite tokens",
        "- Login throttle attempts table",
        "",
        "This is an inspection/archival CSV export, not a restore-ready SQLite backup.",
        "Store it securely: it contains player email addresses and complete play history.",
        "",
    ]

    # Write the zip in memory; datasets in this app are small enough for an
    # admin download, and response no-store prevents caching sensitive data.
    archive_buffer = io.BytesIO()
    with zipfile.ZipFile(archive_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.txt", "\n".join(manifest_lines).encode("utf-8"))
        for filename, payload in files:
            archive.writestr(filename, payload)

    timestamp = generated.strftime("%Y-%m-%d-%H%M%SZ")
    filename = f"power-darts-export-{timestamp}.zip"
    return Response(
        archive_buffer.getvalue(),
        mimetype="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@bp.get("/")
@admin_required
def index():
    """Admin landing page with summary counts and recently created users."""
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
    """List users and create an admin/player with a temporary password."""
    form = CreateUserForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        username = form.username.data.strip()
        if User.query.filter_by(email=email).first():
            form.email.errors.append("That email is already registered.")
        elif username_taken(username):
            form.username.errors.append("That username is taken.")
        else:
            user = User(email=email, username=username, is_admin=form.is_admin.data)
            user.set_password(form.password.data)
            # Force the player to choose their own password on first login.
            user.must_change_password = True
            db.session.add(user)
            db.session.flush()
            # Give the account a cycle immediately so pages have a calendar.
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
    """Issue a one-time temporary password and revoke existing sessions.

    ``set_password`` rotates the session token, so any other browser/remember
    cookie for the target immediately stops authenticating. The temporary
    password is flashed once on the redirect page (not stored in the DB).
    """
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
    """Flip another user's admin flag; self-demotion is blocked."""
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
    """Delete another user and cascade their cycles/attempts/dart sets."""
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
    """List invites and mint a new one-time registration token.

    The raw token is embedded in the invite URL on the listing page; only
    admins can view it and the database export omits it. POST redirects back
    to the list (Post/Redirect/Get) so refreshing does not create duplicates.
    """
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
    """Remove an invite link row (used or unused); its URL stops working."""
    invite = db.session.get(Invite, invite_id) or abort(404)
    db.session.delete(invite)
    db.session.commit()
    flash("Invite removed.", "info")
    return redirect(url_for("admin.invites"))
