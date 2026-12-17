"""WTForms used by the auth and admin screens.

All forms inherit FlaskForm, so CSRF protection and server-side validation are
automatic on POSTs. The forms only cover account/invite flows; scoring input
is validated separately in ``app.games`` because it arrives as structured JSON
from the score pad.
"""

import re

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateField,
    FloatField,
    IntegerField,
    PasswordField,
    StringField,
    SubmitField,
)
from wtforms.validators import (
    DataRequired,
    EqualTo,
    Length,
    NumberRange,
    Optional,
    ValidationError,
)

# Deliberately simple rather than RFC-complete: reject obviously malformed
# addresses without pulling in an email-validator dependency. Whitespace is
# stripped by callers/_strip before persistence.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _strip(value):
    """WTForms filter applied before validation, so length checks see stripped input."""
    return value.strip() if isinstance(value, str) else value


def Email():
    """Lightweight email check (no third-party validator dependency).

    Returns a WTForms validator callable. Empty input is allowed here so the
    optional invite-email field can omit it; required fields use DataRequired
    in addition to this validator.
    """

    def _validate(form, field):
        value = (field.data or "").strip()
        if value and not _EMAIL_RE.match(value):
            raise ValidationError("Enter a valid email address.")

    return _validate


class LoginForm(FlaskForm):
    # Login normalises the email to lowercase in the route; remember maps to
    # Flask-Login's long-lived remember cookie.
    email = StringField("Email", validators=[DataRequired(), Email(), Length(max=255)])
    password = PasswordField("Password", validators=[DataRequired()])
    remember = BooleanField("Keep me signed in")
    submit = SubmitField("Log in")


class SetPasswordForm(FlaskForm):
    """Account activation form rendered by an invite link."""
    username = StringField(
        "Username",
        filters=[_strip],
        validators=[DataRequired(), Length(min=3, max=80)],
    )
    email = StringField("Email", validators=[DataRequired(), Email(), Length(max=255)])
    password = PasswordField("Password", validators=[DataRequired(), Length(min=8)])
    confirm = PasswordField(
        "Confirm password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )
    submit = SubmitField("Save")


class ChangePasswordForm(FlaskForm):
    """Account password change (also used for forced temporary-password reset)."""
    current_password = PasswordField("Current password", validators=[DataRequired()])
    password = PasswordField("New password", validators=[DataRequired(), Length(min=8)])
    confirm = PasswordField(
        "Confirm new password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )
    submit = SubmitField("Update password")


class ResetChallengeForm(FlaskForm):
    """Choose a new Monday-aligned challenge start date."""
    start_date = DateField("New start date", validators=[DataRequired()])
    submit = SubmitField("Start a new challenge")


class DartSetForm(FlaskForm):
    """Add/edit form for a player's dart set and optional weight in grams."""

    name = StringField(
        "Dart set",
        validators=[DataRequired(), Length(min=1, max=80)],
        render_kw={"placeholder": "Black Widows", "autocomplete": "off"},
    )
    weight_grams = FloatField(
        "Weight (g)",
        validators=[Optional(), NumberRange(min=1, max=48)],
        render_kw={"placeholder": "23", "inputmode": "decimal"},
    )
    submit = SubmitField("Add dart set")


class CreateUserForm(FlaskForm):
    """Admin-created user; the route sets must_change_password on success."""
    email = StringField("Email", validators=[DataRequired(), Email(), Length(max=255)])
    username = StringField(
        "Username",
        filters=[_strip],
        validators=[DataRequired(), Length(min=3, max=80)],
    )
    password = PasswordField("Temporary password", validators=[DataRequired(), Length(min=8)])
    is_admin = BooleanField("Administrator")
    submit = SubmitField("Create user")


class InviteForm(FlaskForm):
    """Admin invite generator; ``days`` is bounded to 1-90 days."""
    email = StringField("Email (optional)", validators=[Optional(), Email(), Length(max=255)])
    days = IntegerField(
        "Valid for (days)",
        default=7,
        validators=[DataRequired(), NumberRange(min=1, max=90)],
    )
    submit = SubmitField("Create invite link")
