"""WarmRelay Flask application factory.

Creates the Flask app, registers blueprints, configures CORS,
and initialises repositories and services. Also serves the frontend
so the API and UI share one origin (no CORS issues when running locally).
"""
import os
import secrets
from flask import Flask, jsonify, send_from_directory, request
from werkzeug.exceptions import HTTPException

from app.config import Config

# Absolute path to the frontend folder (served from the same origin as the API)
FRONTEND_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "frontend")
)

from app.repositories.user_repository import UserRepository
from app.repositories.donation_repository import DonationRepository
from app.repositories.request_repository import RequestRepository
from app.repositories.allocation_repository import AllocationRepository
from app.repositories.delivery_repository import DeliveryRepository

from app.services.matching_engine import MatchingEngine
from app.services.allocation_service import AllocationService
from app.services.notification_service import NotificationService

from app.routes.auth import auth_bp
from app.routes.donations import donations_bp
from app.routes.requests import requests_bp
from app.routes.allocations import allocations_bp
from app.routes.deliveries import deliveries_bp


def create_app():
    app = Flask(__name__, static_folder=None, template_folder=None)
    app.config.from_object(Config)

    # ------------------------------------------------------------------
    # Security configuration
    # ------------------------------------------------------------------
    def _is_weak_secret(value):
        raw = str(value or "").strip()
        lowered = raw.lower()
        return (
            len(raw) < 32
            or lowered.startswith("dev-")
            or "change-in-production" in lowered
            or lowered.startswith("changeme")
        )

    secret = str(app.config.get("SECRET_KEY") or "").strip()
    if _is_weak_secret(secret):
        if app.config.get("USE_LOCAL_STORAGE") or app.config.get("FLASK_DEBUG"):
            # Local development: use the configured value or a stable default
            # so sessions survive server restarts.
            secret = secret or "dev-secret-key-change-in-production"
        else:
            # Production: never sign anything with a placeholder key. Generate
            # an ephemeral per-instance key so a misconfigured deploy is not
            # silently insecure. Always pass a random SECRET_KEY in production.
            secret = secrets.token_hex(32)
            app.logger.warning(
                "SECRET_KEY is missing or weak; generated an ephemeral key for "
                "this instance. Set SECRET_KEY to a long random value."
            )
    app.config["SECRET_KEY"] = secret

    cors_allowed = [
        origin.strip().rstrip("/")
        for origin in str(app.config.get("CORS_ORIGINS") or "").split(",")
        if origin.strip()
    ]
    allow_any_origin = "*" in cors_allowed

    def _allowed_origin():
        """Return the origin to echo in CORS headers, or None if disallowed."""
        if allow_any_origin:
            return "*"
        origin = (request.headers.get("Origin") or "").strip().rstrip("/")
        if origin and origin in cors_allowed:
            return origin
        return None

    def _apply_cors(response):
        origin = _allowed_origin()
        if origin:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Headers"] = (
                "Content-Type, Authorization"
            )
            response.headers["Access-Control-Allow-Methods"] = (
                "GET, POST, PUT, DELETE, PATCH, OPTIONS"
            )
            if origin != "*":
                response.headers.add("Vary", "Origin")
        return response

    def _is_api_path():
        return request.path == "/api" or request.path.startswith("/api/")

    @app.after_request
    def add_security_and_cors_headers(response):
        _apply_cors(response)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(self), camera=(), microphone=()"
        )
        proto = (
            request.headers.get("X-Forwarded-Proto")
            or request.headers.get("CloudFront-Forwarded-Proto")
            or ""
        ).lower()
        if request.is_secure or proto == "https":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        # API responses carry user data: never cache them.
        if _is_api_path():
            response.headers["Cache-Control"] = "no-store"
        elif app.config.get("FLASK_DEBUG"):
            response.headers["Cache-Control"] = "no-store, max-age=0"
        else:
            response.headers.setdefault("Cache-Control", "public, max-age=300")
        return response

    # Handle OPTIONS preflight requests before they reach route handlers.
    @app.before_request
    def handle_options_preflight():
        if request.method == "OPTIONS":
            response = app.make_response(("", 204))
            _apply_cors(response)
            if response.headers.get("Access-Control-Allow-Origin"):
                response.headers["Access-Control-Max-Age"] = "86400"
            return response

    # ------------------------------------------------------------------
    # Infrastructure clients (lazy import: boto3 only needed for AWS deploy)
    # ------------------------------------------------------------------
    from app.infrastructure.dynamodb import DynamoDBClient
    from app.infrastructure.cognito import CognitoClient
    from app.infrastructure.s3 import S3Client
    from app.infrastructure.sns import SNSClient

    dynamodb = DynamoDBClient()
    cognito = CognitoClient(secret_key=secret)
    s3 = S3Client()
    sns = SNSClient()

    # ------------------------------------------------------------------
    # Repositories (database-independent interface -> DynamoDB implementation)
    # ------------------------------------------------------------------
    user_repo = UserRepository(dynamodb)
    donation_repo = DonationRepository(dynamodb)
    request_repo = RequestRepository(dynamodb)
    allocation_repo = AllocationRepository(dynamodb)
    delivery_repo = DeliveryRepository(dynamodb)

    # ------------------------------------------------------------------
    # Services
    # ------------------------------------------------------------------
    matching_engine = MatchingEngine(
        donation_repo, request_repo, allocation_repo
    )
    allocation_service = AllocationService(
        allocation_repo, donation_repo, request_repo, delivery_repo
    )
    notification_service = NotificationService(sns)

    # Attach to app for blueprints to access
    app.user_repo = user_repo
    app.donation_repo = donation_repo
    app.request_repo = request_repo
    app.allocation_repo = allocation_repo
    app.delivery_repo = delivery_repo
    app.matching_engine = matching_engine
    app.allocation_service = allocation_service
    app.notification_service = notification_service
    app.cognito = cognito
    app.s3 = s3

    # ------------------------------------------------------------------
    # Register blueprints
    # ------------------------------------------------------------------
    app.register_blueprint(auth_bp, url_prefix="/api/auth")
    app.register_blueprint(donations_bp, url_prefix="/api/donations")
    app.register_blueprint(requests_bp, url_prefix="/api/requests")
    app.register_blueprint(allocations_bp, url_prefix="/api/allocations")
    app.register_blueprint(deliveries_bp, url_prefix="/api/deliveries")

    # ------------------------------------------------------------------
    # Serve the frontend from the same origin as the API (no CORS issues)
    # ------------------------------------------------------------------
    @app.get("/")
    def serve_index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    @app.get("/css/<path:filename>")
    def serve_css(filename):
        return send_from_directory(os.path.join(FRONTEND_DIR, "css"), filename)

    @app.get("/js/<path:filename>")
    def serve_js(filename):
        return send_from_directory(os.path.join(FRONTEND_DIR, "js"), filename)

    @app.get("/<path:filename>")
    def serve_frontend_file(filename):
        # Serve additional frontend files (e.g. test pages) directly
        if filename.startswith("api/"):
            return jsonify({"error": "Not found"}), 404
        return send_from_directory(FRONTEND_DIR, filename)

    # ------------------------------------------------------------------
    # Health check
    # ------------------------------------------------------------------
    @app.get("/api/health")
    def health():
        return jsonify({
            "status": "ok",
            "service": "WarmRelay API",
            "version": "1.0.0",
        }), 200

    @app.errorhandler(HTTPException)
    def http_error(e):
        if _is_api_path():
            return jsonify({"error": e.description or e.name}), e.code or 500
        return e.get_response()

    @app.errorhandler(404)
    def not_found(e):
        return jsonify({"error": "Not found"}), 404

    @app.errorhandler(500)
    def server_error(e):
        app.logger.error("Internal server error: %s", e)
        return jsonify({"error": "Internal server error"}), 500

    return app