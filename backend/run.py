"""WarmRelay - Application entry point.

Run locally:
    python backend/run.py

Or with flask CLI:
    flask --app backend/run run --host 0.0.0.0 --port 5000
"""
import os
from dotenv import load_dotenv

# Load environment variables from .env file if present
load_dotenv()

from app import create_app

app = create_app()

if __name__ == "__main__":
    host = os.getenv("FLASK_HOST", "0.0.0.0")
    port = int(os.getenv("FLASK_PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "0").strip().lower() in ("1", "true", "yes", "on")
    app.run(host=host, port=port, debug=debug)