"""WSGI entry point.

    gunicorn -w 2 -b 0.0.0.0:8000 wsgi:app

Environment variables are supplied by Docker Compose/systemd or exported from
``.env`` in the shell before starting the process; config.py reads them at
import time. Docker Compose loads ``.env`` automatically.

For local development use the Flask CLI instead:

    set -a; . ./.env; set +a
    flask --app app run --debug
"""

from app import create_app

app = create_app()
