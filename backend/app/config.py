"""WarmRelay configuration.

Reads settings from environment variables with sensible local defaults.
Copy .env.example to .env and adjust for your environment.
"""
import os
from dotenv import load_dotenv

load_dotenv()


def env_bool(name, default=False):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def env_int(name, default):
    value = os.getenv(name)
    if value is None or not str(value).strip():
        return default
    try:
        return int(str(value).strip())
    except ValueError:
        return default


class Config:
    # Security: always set SECRET_KEY to a long random value in production.
    # (Local development falls back to the .env example value.)
    SECRET_KEY = os.getenv("SECRET_KEY", "")
    # Debug defaults to OFF; local .env sets FLASK_DEBUG=1 explicitly.
    FLASK_DEBUG = env_bool("FLASK_DEBUG", False)

    # Comma-separated list of allowed browser origins, or "*" for any origin.
    # Same-origin deployments (frontend served by this app / CloudFront) do
    # not need CORS at all; lock this down when hosting the frontend elsewhere.
    CORS_ORIGINS = os.getenv("CORS_ORIGINS", "")

    # Lifetime of app-issued (non-Cognito) session tokens, in seconds.
    TOKEN_TTL_SECONDS = env_int("TOKEN_TTL_SECONDS", 7 * 24 * 3600)

    # Maximum accepted request body size (megabytes).
    MAX_CONTENT_LENGTH = env_int("MAX_CONTENT_LENGTH_MB", 2) * 1024 * 1024

    # On AWS Lambda the runtime sets AWS_REGION automatically (reserved name,
    # do not set it in the SAM template); local .env sets it explicitly.
    AWS_REGION = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "ap-south-1"
    DYNAMODB_TABLE_PREFIX = os.getenv("DYNAMODB_TABLE_PREFIX", "warmrelay-dev")
    DYNAMODB_ENDPOINT_URL = os.getenv("DYNAMODB_ENDPOINT_URL", None)
    # Safe default: real AWS DynamoDB. Local offline development sets
    # USE_LOCAL_STORAGE=true in .env (see .env.example).
    USE_LOCAL_STORAGE = env_bool("USE_LOCAL_STORAGE", False)

    # Cognito
    COGNITO_USER_POOL_ID = os.getenv("COGNITO_USER_POOL_ID", "")
    COGNITO_CLIENT_ID = os.getenv("COGNITO_CLIENT_ID", "")
    COGNITO_CLIENT_SECRET = os.getenv("COGNITO_CLIENT_SECRET", "")
    COGNITO_REGION = os.getenv("COGNITO_REGION", "ap-south-1")
    USE_COGNITO = env_bool("USE_COGNITO", False)

    # Google Sign-In ("Continue with Google")
    # Real mode: set GOOGLE_CLIENT_ID to a Google Cloud OAuth 2.0 Web Client ID
    # (authorised redirect URI: http://localhost:5000 for local dev).
    # Demo mode: when GOOGLE_CLIENT_ID is empty and GOOGLE_DEMO_MODE is true,
    # the button opens a Google-style account chooser and signs in locally so
    # the flow works offline without Google Cloud credentials.
    GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
    GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
    # Demo mode is opt-in and only works when GOOGLE_CLIENT_ID is empty.
    # Never enable it in production (production has no client ID -> disabled).
    GOOGLE_DEMO_MODE = env_bool("GOOGLE_DEMO_MODE", False)

    # S3
    S3_BUCKET = os.getenv("S3_BUCKET", "")
    S3_REGION = os.getenv("S3_REGION", "ap-south-1")
    USE_S3 = env_bool("USE_S3", False)

    # SNS
    SNS_TOPIC_ARN = os.getenv("SNS_TOPIC_ARN", "")
    USE_SNS = env_bool("USE_SNS", False)

    # App
    APP_NAME = os.getenv("APP_NAME", "WarmRelay")
    PILOT_CITY = os.getenv("PILOT_CITY", "Hyderabad")

    # DynamoDB table names
    @property
    def table_users(self):
        return f"{self.DYNAMODB_TABLE_PREFIX}-users"

    @property
    def table_donations(self):
        return f"{self.DYNAMODB_TABLE_PREFIX}-donations"

    @property
    def table_requests(self):
        return f"{self.DYNAMODB_TABLE_PREFIX}-requests"

    @property
    def table_allocations(self):
        return f"{self.DYNAMODB_TABLE_PREFIX}-allocations"

    @property
    def table_deliveries(self):
        return f"{self.DYNAMODB_TABLE_PREFIX}-deliveries"

    @property
    def table_notifications(self):
        return f"{self.DYNAMODB_TABLE_PREFIX}-notifications"