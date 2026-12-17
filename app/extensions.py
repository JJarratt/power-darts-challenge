"""Shared Flask extensions.

Kept in a separate module so models and blueprints can import them without
creating circular imports through the app factory.
"""

from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()

login_manager.login_view = "auth.login"
login_manager.login_message = "Log in to keep score."
login_manager.login_message_category = "info"
login_manager.session_protection = "basic"
