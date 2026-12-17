"""WTForms used by the auth and admin screens."""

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

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _strip(value):
    """WTForms filter applied before validation, so length checks see stripped input."""
    return value.strip() if isinstance(value, str) else value


def Email():
    """Lightweight email check (no third-party validator dependency)."""

    def _validate(form, field):
        value = (field.data or "").strip()
        if value and not _EMAIL_RE.match(value):
            raise ValidationError("Enter a valid email address.")

    return _validate


class LoginForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email(), Length(max=255)])
    password = PasswordField("Password", validators=[DataRequired()])
    remember = BooleanField("Keep me signed in")
    submit = SubmitField("Log in")


class SetPasswordForm(FlaskForm):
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
    current_password = PasswordField("Current password", validators=[DataRequired()])
    password = PasswordField("New password", validators=[DataRequired(), Length(min=8)])
    confirm = PasswordField(
        "Confirm new password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )
    submit = SubmitField("Update password")


class ResetChallengeForm(FlaskForm):
    start_date = DateField("New start date", validators=[DataRequired()])
    submit = SubmitField("Start a new challenge")


class DartSetForm(FlaskForm):
    name = StringField(
        "Dart set",
        filters=[_strip],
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
    email = StringField("Email (optional)", validators=[Optional(), Email(), Length(max=255)])
    days = IntegerField(
        "Valid for (days)",
        default=7,
        validators=[DataRequired(), NumberRange(min=1, max=90)],
    )
    submit = SubmitField("Create invite link")
