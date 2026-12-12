"""WSGI entry point.

    gunicorn -w 2 -b 0.0.0.0:8000 wsgi:app

For local development use the Flask CLI instead:

    flask --app app run --debug
"""

from dotenv import load_dotenv

# Load .env before importing the app: config.py reads os.environ at import time.
# Existing environment variables take precedence, so production deployments can
# still inject settings directly or via systemd/Compose.
load_dotenv()

from app import create_app  # noqa: E402

app = create_app()
