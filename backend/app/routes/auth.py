"""Authentication routes.

Supports two modes:
- Production: Amazon Cognito ID tokens (USE_COGNITO=true)
- Local development: signed HMAC session tokens (USE_COGNITO=false)

Endpoints:
  POST /api/auth/register
  POST /api/auth/login
  POST /api/auth/google       (Continue with Google: real ID token or local demo)
  GET  /api/auth/providers    (which social login modes are available)
  POST /api/auth/logout
  GET  /api/auth/me
  PUT  /api/auth/profile      (update optional profile fields: mobile, address, ...)
"""
import re
import uuid

from flask import Blueprint, request, jsonify, current_app
from werkzeug.security import generate_password_hash, check_password_hash

from app.models.user import User, now_iso
from app.infrastructure.cognito import CognitoAuthError

auth_bp = Blueprint("auth", __name__)


def _public_user(user):
    """Copy of a stored user without secrets (never expose password_hash)."""
    if not user:
        return None
    return {k: v for k, v in user.items() if k != "password_hash"}

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^\+?[0-9]{7,15}$")
PINCODE_RE = re.compile(r"^[0-9]{6}$")

# Optional profile fields a user may fill in (or leave blank for privacy).
OPTIONAL_PROFILE_FIELDS = ("phone", "address", "city", "pincode", "organization")


def _require_json():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, jsonify({"error": "JSON body required"}), 400
    return data, None, None


def _bearer_token():
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:].strip()
    return ""


def _current_user():
    payload = current_app.cognito.verify_token(_bearer_token())
    if not payload:
        return None
    return current_app.user_repo.get(payload.get("sub"))


def _clean_text(value, max_len=200):
    return str(value or "").strip()[:max_len]


def _clean_phone(value):
    """Mobile number is optional. Empty is allowed; otherwise validate loosely."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    digits = re.sub(r"[\s\-()]", "", raw)
    if not PHONE_RE.match(digits):
        raise ValueError(
            "Enter a valid mobile number (7-15 digits, optional +country code)"
        )
    return raw


def _clean_pincode(value):
    """Pincode is optional. Empty is allowed; otherwise must be 6 digits."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    if not PINCODE_RE.match(raw):
        raise ValueError("Pincode must be 6 digits")
    return raw


def _clean_optional_profile(data):
    """Validate all optional profile fields. Raises ValueError on bad input."""
    return {
        "phone": _clean_phone(data.get("phone")),
        "address": _clean_text(data.get("address"), 300),
        "city": _clean_text(data.get("city"), 80),
        "pincode": _clean_pincode(data.get("pincode")),
        "organization": _clean_text(data.get("organization"), 120),
    }


@auth_bp.post("/register")
def register():
    data, err_res, err_code = _require_json()
    if err_res:
        return err_res, err_code

    name = _clean_text(data.get("name"), 80)
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")
    role = data.get("role") or "donor"

    if not name or not email or not password:
        return jsonify({"error": "Name, email and password are required"}), 400
    if not EMAIL_RE.match(email):
        return jsonify({"error": "Enter a valid email address"}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters"}), 400
    if len(password) > 128:
        return jsonify({"error": "Password is too long"}), 400
    if role not in ("donor", "ngo", "volunteer"):
        return jsonify({"error": "Invalid role"}), 400

    try:
        profile = _clean_optional_profile(data)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    user_repo = current_app.user_repo
    if user_repo.get_by_email(email):
        return jsonify({"error": "Email already registered"}), 409

    if current_app.cognito.use_cognito:
        # Production: Cognito owns credentials and issues the ID token.
        if len(password) < 8:
            return jsonify({"error": "Password must be at least 8 characters"}), 400
        try:
            result = current_app.cognito.register_with_cognito(
                email, password, name, role
            )
        except CognitoAuthError as exc:
            return jsonify({"error": exc.message}), exc.status
        if result.get("needs_confirmation"):
            return jsonify({
                "ok": True,
                "needs_confirmation": True,
                "email": email,
                "message": "A verification code was sent to your email. Enter it to complete signup.",
            }), 200
        if not result.get("sub"):
            return jsonify({"error": "Could not create the account right now"}), 503
        user = User(
            user_id=result["sub"],
            name=name,
            email=email,
            role=role,
            phone=profile["phone"],
            city=profile["city"],
            pincode=profile["pincode"],
            address=profile["address"],
            organization=profile["organization"],
            is_verified=True,
            created_at=now_iso(),
            auth_provider="cognito",
        )
        item = user.to_dict()
        user_repo.create(item)
        return jsonify({
            "ok": True,
            "token": result["token"],
            "user": _public_user(item),
        }), 201

    user = User(
        user_id=f"user_{uuid.uuid4().hex[:12]}",
        name=name,
        email=email,
        role=role,
        phone=profile["phone"],
        city=profile["city"],
        pincode=profile["pincode"],
        address=profile["address"],
        organization=profile["organization"],
        created_at=now_iso(),
    )
    item = user.to_dict()
    item["password_hash"] = generate_password_hash(password)
    user_repo.create(item)

    # Local development: issue a signed session token. In production Cognito
    # issued the token above.
    token = current_app.cognito.issue_local_token(user)
    return jsonify({
        "ok": True,
        "token": token,
        "user": _public_user(item),
    }), 201


@auth_bp.post("/confirm-signup")
def confirm_signup():
    """Confirm Cognito email verification code and complete signup."""
    data, err_res, err_code = _require_json()
    if err_res:
        return err_res, err_code

    email = str(data.get("email") or "").strip().lower()
    code = str(data.get("code") or "").strip()
    password = str(data.get("password") or "")
    name = _clean_text(data.get("name"), 80)
    role = data.get("role", "donor")
    if role not in ("donor", "ngo", "volunteer"):
        return jsonify({"error": "Invalid role"}), 400
    if not email or not EMAIL_RE.match(email):
        return jsonify({"error": "A valid email is required"}), 400
    if not code:
        return jsonify({"error": "Verification code is required"}), 400
    if not name:
        return jsonify({"error": "Name is required"}), 400
    if not password:
        return jsonify({"error": "Password is required"}), 400

    try:
        profile = _clean_optional_profile(data)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    user_repo = current_app.user_repo
    existing = user_repo.get_by_email(email)
    if existing:
        # Already confirmed/created; just sign in.
        if not current_app.cognito.use_cognito:
            return jsonify({"error": "Email already registered"}), 409
        try:
            result = current_app.cognito.login_with_cognito(email, password)
        except CognitoAuthError as exc:
            return jsonify({"error": exc.message}), exc.status
        return jsonify({"ok": True, "token": result["token"], "user": _public_user(existing)}), 200

    if not current_app.cognito.use_cognito:
        return jsonify({"error": "Email confirmation is not required in local mode"}), 400

    try:
        result = current_app.cognito.confirm_cognito_signup(email, password, code, name, role)
    except CognitoAuthError as exc:
        return jsonify({"error": exc.message}), exc.status

    sub = result.get("sub") or ""
    if not sub:
        return jsonify({"error": "Could not complete signup"}), 503

    # Avoid duplicate record if one was created by another flow.
    existing_by_sub = user_repo.get(sub)
    if existing_by_sub:
        return jsonify({"ok": True, "token": result["token"], "user": _public_user(existing_by_sub)}), 200

    user = User(
        user_id=sub,
        name=name,
        email=email,
        role=role,
        phone=profile["phone"],
        city=profile["city"],
        pincode=profile["pincode"],
        address=profile["address"],
        organization=profile["organization"],
        is_verified=True,
        created_at=now_iso(),
        auth_provider="cognito",
    )
    item = user.to_dict()
    user_repo.create(item)
    return jsonify({"ok": True, "token": result["token"], "user": _public_user(item)}), 201


@auth_bp.post("/resend-confirmation")
def resend_confirmation():
    data, err_res, err_code = _require_json()
    if err_res:
        return err_res, err_code
    email = str(data.get("email") or "").strip().lower()
    if not email or not EMAIL_RE.match(email):
        return jsonify({"error": "A valid email is required"}), 400
    if not current_app.cognito.use_cognito:
        return jsonify({"ok": True, "message": "Confirmation is not required in local mode."}), 200
    try:
        current_app.cognito.resend_cognito_confirmation(email)
    except CognitoAuthError as exc:
        return jsonify({"error": exc.message}), exc.status
    return jsonify({"ok": True, "message": "A new verification code was sent to your email."}), 200


@auth_bp.post("/forgot-password")
def forgot_password():
    data, err_res, err_code = _require_json()
    if err_res:
        return err_res, err_code
    email = str(data.get("email") or "").strip().lower()
    if not email or not EMAIL_RE.match(email):
        return jsonify({"error": "A valid email is required"}), 400
    if not current_app.cognito.use_cognito:
        return jsonify({"error": "Password reset by email is available in the deployed AWS version. In local mode, create a new account or update your local data."}), 400
    try:
        current_app.cognito.forgot_password(email)
    except CognitoAuthError as exc:
        return jsonify({"error": exc.message}), exc.status
    return jsonify({"ok": True, "message": "If this email is registered, a password reset code was sent."}), 200


@auth_bp.post("/reset-password")
def reset_password():
    data, err_res, err_code = _require_json()
    if err_res:
        return err_res, err_code
    email = str(data.get("email") or "").strip().lower()
    code = str(data.get("code") or "").strip()
    new_password = str(data.get("new_password") or "")
    if not email or not EMAIL_RE.match(email):
        return jsonify({"error": "A valid email is required"}), 400
    if not code:
        return jsonify({"error": "Reset code is required"}), 400
    if len(new_password) < 8:
        return jsonify({"error": "New password must be at least 8 characters"}), 400
    if not current_app.cognito.use_cognito:
        return jsonify({"error": "Password reset by email is available in the deployed AWS version."}), 400
    try:
        current_app.cognito.confirm_forgot_password(email, code, new_password)
    except CognitoAuthError as exc:
        return jsonify({"error": exc.message}), exc.status
    return jsonify({"ok": True, "message": "Password reset successful. You can now sign in."}), 200


@auth_bp.post("/login")
def login():
    data, err_res, err_code = _require_json()
    if err_res:
        return err_res, err_code

    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")

    if not email or not password:
        return jsonify({"error": "Email and password are required"}), 400

    user_repo = current_app.user_repo
    if current_app.cognito.use_cognito:
        # Production: verify the password with Cognito and return its ID token.
        try:
            result = current_app.cognito.login_with_cognito(email, password)
        except CognitoAuthError as exc:
            return jsonify({"error": exc.message}), exc.status
        user = user_repo.get(result.get("sub") or "")
        if not user:
            return jsonify({
                "error": "This account is not linked to WarmRelay yet. Please sign up."
            }), 401
        return jsonify({
            "ok": True,
            "token": result["token"],
            "user": _public_user(user),
        }), 200

    user = user_repo.get_by_email(email)
    if not user:
        return jsonify({"error": "Invalid email or password"}), 401

    if not user.get("password_hash"):
        provider = user.get("auth_provider", "password")
        if provider in ("google", "google_demo"):
            return jsonify({
                "error": "This account uses Google sign-in. Please use Continue with Google."
            }), 401
        return jsonify({"error": "Invalid email or password"}), 401

    if not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "Invalid email or password"}), 401

    token = current_app.cognito.issue_local_token(User.from_dict(user))
    return jsonify({
        "ok": True,
        "token": token,
        "user": _public_user(user),
    }), 200


@auth_bp.get("/providers")
def providers():
    """Tell the frontend how 'Continue with Google' should behave.

    - enabled: a real GOOGLE_CLIENT_ID is configured -> redirect to Google
    - demo: no client ID, local demo mode allowed -> show account chooser
    """
    client_id = current_app.config.get("GOOGLE_CLIENT_ID", "") or ""
    demo = bool(current_app.config.get("GOOGLE_DEMO_MODE", False)) and not client_id
    return jsonify({
        "google": {
            "enabled": bool(client_id),
            "client_id": client_id,  # public OAuth client ID (safe to expose)
            "demo": demo,
        }
    }), 200


def _google_session(profile, data, provider):
    """Find or create the WarmRelay user for a Google profile, issue a token.

    Only data that actually came from Google or that the user explicitly typed
    is stored. No placeholder city/address/phone is ever invented.
    """
    email = profile["email"]
    name = _clean_text(
        profile.get("name") or email.split("@")[0].replace(".", " ").title(), 80
    )
    # The client may ask which role the user is joining as
    # (donor / ngo / volunteer).
    requested_role = data.get("role")
    if requested_role is not None and requested_role not in (
        "donor", "ngo", "volunteer"
    ):
        return jsonify({"error": "Invalid role"}), 400

    try:
        supplied = _clean_optional_profile(data)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    user_repo = current_app.user_repo
    existing = user_repo.get_by_email(email)
    created = False
    use_cognito = current_app.cognito.use_cognito

    token = ""
    cognito_sub = ""
    if existing:
        effective_name = existing.get("name") or name
        effective_role = existing.get("role") or requested_role or "donor"
    else:
        effective_name = name
        effective_role = requested_role or "donor"

    if use_cognito:
        # Production: give the Google-verified user a Cognito identity so the
        # session token is a real, verifiable Cognito ID token.
        try:
            result = current_app.cognito.google_tokens(
                email, effective_name, effective_role
            )
        except CognitoAuthError as exc:
            return jsonify({"error": exc.message}), exc.status
        cognito_sub = result.get("sub") or ""
        if not cognito_sub:
            return jsonify({"error": "Google sign-in could not be completed"}), 503
        token = result["token"]

    if existing:
        # A record created before Cognito was enabled may be keyed by a random
        # local id. Move it to the Cognito sub so token verification finds it.
        if use_cognito and existing.get("user_id") != cognito_sub:
            migrated = dict(existing)
            migrated["user_id"] = cognito_sub
            user_repo.create(migrated)
            user_repo.delete(existing["user_id"])
            existing = migrated
        user = existing
        changes = {}
        if not user.get("is_verified"):
            changes["is_verified"] = True
        # The Google flow may have asked which role the user is joining as.
        if (requested_role in ("donor", "ngo", "volunteer")
                and requested_role != user.get("role")):
            changes["role"] = requested_role
        # Only fill optional profile fields the user explicitly supplied and
        # that are still empty - never overwrite or invent data.
        for field in OPTIONAL_PROFILE_FIELDS:
            if supplied.get(field) and not user.get(field):
                changes[field] = supplied[field]
        if changes:
            updated = user_repo.update(user["user_id"], changes)
            if updated:
                user = updated
    else:
        user_obj = User(
            user_id=cognito_sub or f"user_{uuid.uuid4().hex[:12]}",
            name=name,
            email=email,
            role=effective_role,
            phone=supplied["phone"],
            city=supplied["city"],
            pincode=supplied["pincode"],
            address=supplied["address"],
            organization=supplied["organization"],
            is_verified=True,
            created_at=now_iso(),
            auth_provider=provider,
        )
        user = user_obj.to_dict()
        user_repo.create(user)
        created = True

    if not token:
        # Local development: signed session token.
        token = current_app.cognito.issue_local_token(User.from_dict(user))
    return jsonify({
        "ok": True,
        "token": token,
        "user": _public_user(user),
        "provider": provider,
        "created": created,
    }), (201 if created else 200)


@auth_bp.post("/google")
def google_login():
    """Sign in / sign up with Google.

    Body (real mode):   {"credential": "<Google ID token JWT>", "nonce": "..."}
    Body (demo mode):   {"demo": true, "email": "...", "name": "...", "role": "...", "city": "..."}

    Optional profile fields (phone, address, city, pincode, organization) may
    be included; they are stored only if the user actually provided them.

    Demo mode only works when no GOOGLE_CLIENT_ID is configured and
    GOOGLE_DEMO_MODE is enabled, so it can never be abused in production.
    """
    data, err_res, err_code = _require_json()
    if err_res:
        return err_res, err_code

    client_id = current_app.config.get("GOOGLE_CLIENT_ID", "") or ""
    credential = str(data.get("credential") or "").strip()

    if credential:
        # ---- Real Google ID token verification ----
        if not client_id:
            return jsonify({
                "error": "Google Sign-In is not configured. Set GOOGLE_CLIENT_ID on the server."
            }), 400
        from app.infrastructure.google_auth import verify_google_id_token

        profile = verify_google_id_token(credential, client_id)
        if not profile:
            current_app.logger.warning(
                "Google sign-in rejected: ID token verification failed (client_id=%s...)",
                client_id[:18],
            )
            return jsonify({"error": "Invalid or expired Google token"}), 401
        nonce = str(data.get("nonce") or "").strip()
        if nonce and profile.get("nonce") != nonce:
            current_app.logger.warning(
                "Google sign-in rejected: nonce mismatch (token nonce present=%s)",
                bool(profile.get("nonce")),
            )
            return jsonify({"error": "Google sign-in could not be verified (nonce mismatch)"}), 401
        return _google_session(profile, data, "google")

    # ---- Local demo mode (offline, no Google Cloud project needed) ----
    demo_allowed = (
        not client_id and bool(current_app.config.get("GOOGLE_DEMO_MODE", False))
    )
    if not demo_allowed:
        return jsonify({
            "error": "Google Sign-In requires GOOGLE_CLIENT_ID on the server."
        }), 400

    email = str(data.get("email") or "").strip().lower()
    name = _clean_text(data.get("name"), 80)
    if not email or not EMAIL_RE.match(email):
        return jsonify({"error": "A valid Google email is required"}), 400
    if not name:
        name = email.split("@")[0].replace(".", " ").title()

    profile = {"email": email, "name": name, "sub": f"demo-{email}"}
    return _google_session(profile, data, "google_demo")


@auth_bp.post("/logout")
def logout():
    token = _bearer_token()
    if token:
        current_app.cognito.revoke_local_token(token)
    return jsonify({"ok": True}), 200


@auth_bp.get("/me")
def me():
    payload = current_app.cognito.verify_token(_bearer_token())
    if not payload:
        return jsonify({"error": "Unauthorized"}), 401

    user_repo = current_app.user_repo
    user = user_repo.get(payload.get("sub"))
    if not user:
        return jsonify({"error": "User not found"}), 404
    return jsonify({"user": _public_user(user)}), 200


@auth_bp.route("/profile", methods=["PUT", "PATCH"])
def update_profile():
    """Update the signed-in user's profile.

    Mobile number, address, city, pincode and organisation are all optional:
    send "" (or omit the field) to leave it blank. Auth users are identified
    by the Bearer token; email and role cannot be changed here.
    """
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    data, err_res, err_code = _require_json()
    if err_res:
        return err_res, err_code

    changes = {}
    if "name" in data:
        name = _clean_text(data.get("name"), 80)
        if not name:
            return jsonify({"error": "Name cannot be empty"}), 400
        changes["name"] = name

    try:
        if "phone" in data:
            changes["phone"] = _clean_phone(data.get("phone"))
        if "address" in data:
            changes["address"] = _clean_text(data.get("address"), 300)
        if "city" in data:
            changes["city"] = _clean_text(data.get("city"), 80)
        if "pincode" in data:
            changes["pincode"] = _clean_pincode(data.get("pincode"))
        if "organization" in data:
            changes["organization"] = _clean_text(data.get("organization"), 120)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    if not changes:
        return jsonify({"ok": True, "user": _public_user(user)}), 200

    updated = current_app.user_repo.update(user["user_id"], changes)
    if not updated:
        return jsonify({"error": "User not found"}), 404
    return jsonify({"ok": True, "user": _public_user(updated)}), 200
