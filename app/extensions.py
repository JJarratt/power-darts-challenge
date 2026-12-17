"""Shared Flask extensions.

Kept in a separate module so models and blueprints can import them without
creating circular imports through the app factory.
"""

from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect

# Extensions are instantiated once here and bound to each app in create_app().
# Keeping them unbound until init_app() mirrors Flask's extension pattern and
# lets tests create isolated apps/databases.
db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()

# Flask-Login sends unauthenticated browser requests here and flashes this
# message; API routes are protected by @login_required too and rely on the
# standard login redirect for JSON requests that arrive without a session.
login_manager.login_view = "auth.login"
login_manager.login_message = "Log in to keep score."
login_manager.login_message_category = "info"
# Basic protection invalidates sessions whose client fingerprint changes
# materially, without the false positives "strong" can cause behind proxies.
login_manager.session_protection = "basic"
