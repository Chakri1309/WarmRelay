"""Amazon Cognito client with a signed-token local fallback.

- USE_COGNITO=true  -> production mode: accounts and sessions live in an
  Amazon Cognito User Pool. This module signs up users, authenticates them,
  and verifies Cognito ID tokens (RS256 against the pool's JWKS endpoint).
  "Continue with Google" accounts are verified by the backend (Google ID
  token) and then given a matching Cognito user + ID token, so every session
  token is a real Cognito-issued JWT.
- USE_COGNITO=false -> local development mode: stateless HMAC-signed tokens
  (SECRET_KEY) with an in-memory logout revocation list. No AWS account is
  needed, and sessions survive server restarts.
"""
import time
import uuid
from functools import lru_cache

import requests
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from jose import jwt

from app.config import Config

_DEV_SECRET = "dev-secret-key-change-in-production"


class CognitoAuthError(Exception):
    """An authentication failure with a user-safe message and HTTP status."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def _error_code(exc):
    """Best-effort extraction of the AWS error code from a botocore error."""
    response = getattr(exc, "response", None) or {}
    return str((response.get("Error") or {}).get("Code") or "")


def _error_message(exc):
    response = getattr(exc, "response", None) or {}
    return str((response.get("Error") or {}).get("Message") or "")


def _attr(attributes, name):
    for item in attributes or []:
        if item.get("Name") == name:
            return item.get("Value") or ""
    return ""


class CognitoClient:
    def __init__(self, secret_key=None):
        self.config = Config()
        self.use_cognito = bool(
            self.config.USE_COGNITO
            and self.config.COGNITO_USER_POOL_ID
            and self.config.COGNITO_CLIENT_ID
        )
        # Local / non-Cognito sessions: stateless signed tokens.
        self._secret = secret_key or self.config.SECRET_KEY or _DEV_SECRET
        self._serializer = URLSafeTimedSerializer(self._secret, salt="warmrelay-auth")
        self._revoked = {}  # jti -> expiry epoch (in-memory logout list)
        self._token_ttl = int(getattr(self.config, "TOKEN_TTL_SECONDS", 604800))
        self._idp_client = None
        self._jwks_url = None
        if self.use_cognito:
            region = self.config.COGNITO_REGION
            pool_id = self.config.COGNITO_USER_POOL_ID
            self._jwks_url = (
                f"https://cognito-idp.{region}.amazonaws.com/{pool_id}/.well-known/jwks.json"
            )

    # ------------------------------------------------------------------
    # Local development auth (signed, stateless tokens)
    # ------------------------------------------------------------------
    def issue_local_token(self, user):
        if self.use_cognito:
            raise RuntimeError(
                "issue_local_token() must not be used when USE_COGNITO=true"
            )
        payload = {
            "sub": user.user_id,
            "email": user.email,
            "role": user.role,
            "name": user.name,
            "jti": uuid.uuid4().hex,
        }
        return self._serializer.dumps(payload)

    def verify_local_token(self, token):
        try:
            data = self._serializer.loads(token, max_age=self._token_ttl)
        except (BadSignature, SignatureExpired):
            return None
        if not isinstance(data, dict) or not data.get("sub"):
            return None
        jti = data.get("jti")
        if jti and self._revoked.get(jti, 0) > time.time():
            return None
        return {
            "sub": data["sub"],
            "email": data.get("email", ""),
            "role": data.get("role", "donor"),
            "name": data.get("name", ""),
        }

    def revoke_local_token(self, token):
        try:
            data = self._serializer.loads(token, max_age=self._token_ttl)
        except (BadSignature, SignatureExpired):
            return
        if not isinstance(data, dict):
            return
        jti = data.get("jti")
        if not jti:
            return
        now = time.time()
        # Prune expired revocations so the list cannot grow without bound.
        self._revoked = {k: v for k, v in self._revoked.items() if v > now}
        self._revoked[jti] = now + self._token_ttl

    # ------------------------------------------------------------------
    # Cognito auth (production)
    # ------------------------------------------------------------------
    def _idp(self):
        """Lazily create the boto3 Cognito Identity Provider client."""
        if self._idp_client is None:
            import boto3  # imported lazily so local mode does not need boto3

            self._idp_client = boto3.client(
                "cognito-idp", region_name=self.config.COGNITO_REGION
            )
        return self._idp_client

    def _initiate_auth(self, idp, email, password):
        """USER_PASSWORD_AUTH against the app client; returns the ID token."""
        try:
            resp = idp.initiate_auth(
                ClientId=self.config.COGNITO_CLIENT_ID,
                AuthFlow="USER_PASSWORD_AUTH",
                AuthParameters={"USERNAME": email, "PASSWORD": password},
            )
        except Exception as exc:
            code = _error_code(exc)
            if code in (
                "NotAuthorizedException",
                "UserNotFoundException",
                "InvalidParameterException",
            ):
                raise CognitoAuthError("Invalid email or password", 401)
            if code == "UserNotConfirmedException":
                raise CognitoAuthError("This account is not confirmed yet", 401)
            if code == "PasswordResetRequiredException":
                raise CognitoAuthError("A password reset is required", 401)
            raise CognitoAuthError("Authentication service is temporarily unavailable", 503)

        result = resp.get("AuthenticationResult") or {}
        token = result.get("IdToken")
        if not token:
            # A challenge (for example NEW_PASSWORD_REQUIRED) was returned.
            raise CognitoAuthError(
                "Sign-in needs an extra step that is not supported by this app", 401
            )
        return token

    def register_with_cognito(self, email, password, name, role):
        """Create a Cognito user and require email-code confirmation.

        Returns {"needs_confirmation": True, "sub": <Cognito sub>}.
        Raises CognitoAuthError on failure.
        """
        idp = self._idp()
        pool = self.config.COGNITO_USER_POOL_ID
        try:
            resp = idp.sign_up(
                ClientId=self.config.COGNITO_CLIENT_ID,
                Username=email,
                Password=password,
                UserAttributes=[
                    {"Name": "email", "Value": email},
                    {"Name": "name", "Value": name},
                ],
            )
            sub = str(resp.get("UserSub") or "")
        except Exception as exc:
            code = _error_code(exc)
            if code == "UsernameExistsException":
                # An earlier attempt may have created the user but not finished
                # confirming it. Resend the code if still unconfirmed.
                try:
                    existing = idp.admin_get_user(UserPoolId=pool, Username=email)
                except Exception:
                    existing = {}
                if existing.get("UserStatus") != "UNCONFIRMED":
                    raise CognitoAuthError("Email already registered", 409)
                try:
                    idp.resend_confirmation_code(
                        ClientId=self.config.COGNITO_CLIENT_ID,
                        Username=email,
                    )
                except Exception:
                    # User may need to restart signup; surface a clear message.
                    raise CognitoAuthError(
                        "This email is already registered but not verified. Please use the verification code we sent, or try signing in.",
                        409,
                    )
                sub = _attr(existing.get("UserAttributes") or [], "sub")
                return {"needs_confirmation": True, "sub": sub, "resent": True}
            if code == "InvalidPasswordException":
                raise CognitoAuthError(
                    _error_message(exc) or "Password does not meet the requirements", 400
                )
            if code == "InvalidParameterException":
                raise CognitoAuthError(
                    _error_message(exc) or "Invalid account details", 400
                )
            raise CognitoAuthError("Could not create the account right now", 503)

        return {"needs_confirmation": True, "sub": sub}

    def confirm_cognito_signup(self, email, password, code, name, role):
        """Confirm a Cognito signup with the emailed code, then sign in.

        Returns {"token": <Cognito ID token>, "sub": <Cognito sub>}.
        """
        idp = self._idp()
        pool = self.config.COGNITO_USER_POOL_ID
        try:
            idp.confirm_sign_up(
                ClientId=self.config.COGNITO_CLIENT_ID,
                Username=email,
                ConfirmationCode=code,
            )
        except Exception as exc:
            err = _error_code(exc)
            if err == "CodeMismatchException":
                raise CognitoAuthError("Incorrect verification code", 400)
            if err == "ExpiredCodeException":
                raise CognitoAuthError("Verification code expired. Please request a new code.", 400)
            if err == "NotAuthorizedException":
                # Already confirmed is fine; continue to sign in.
                pass
            elif err == "UserNotFoundException":
                raise CognitoAuthError("No pending signup found for this email", 404)
            else:
                # If already confirmed, Cognito may return NotAuthorized/other; try sign-in.
                if "Current status is CONFIRMED" not in _error_message(exc):
                    raise CognitoAuthError(_error_message(exc) or "Could not verify the code", 400)

        try:
            idp.admin_update_user_attributes(
                UserPoolId=pool,
                Username=email,
                UserAttributes=[
                    {"Name": "name", "Value": name},
                    {"Name": "custom:role", "Value": role},
                    {"Name": "email_verified", "Value": "true"},
                ],
            )
        except Exception:
            # Non-fatal; user can still sign in.
            pass

        token = self._initiate_auth(idp, email, password)
        return {"token": token, "sub": self._sub_from_token(token)}

    def resend_cognito_confirmation(self, email):
        """Resend Cognito signup confirmation code."""
        idp = self._idp()
        try:
            idp.resend_confirmation_code(
                ClientId=self.config.COGNITO_CLIENT_ID,
                Username=email,
            )
        except Exception as exc:
            err = _error_code(exc)
            if err == "UserNotFoundException":
                raise CognitoAuthError("No account found for this email", 404)
            if err == "InvalidParameterException":
                raise CognitoAuthError("This account is already confirmed. Please sign in.", 400)
            if err == "LimitExceededException":
                raise CognitoAuthError("Too many attempts. Please wait a moment and try again.", 429)
            raise CognitoAuthError("Could not resend the code right now", 503)
        return {"ok": True}

    def forgot_password(self, email):
        """Send a password reset code to the user's email via Cognito."""
        idp = self._idp()
        try:
            idp.forgot_password(
                ClientId=self.config.COGNITO_CLIENT_ID,
                Username=email,
            )
        except Exception as exc:
            err = _error_code(exc)
            if err == "UserNotFoundException":
                # Do not reveal whether email exists.
                return {"ok": True}
            if err == "LimitExceededException":
                raise CognitoAuthError("Too many attempts. Please wait a moment and try again.", 429)
            if err == "InvalidParameterException":
                raise CognitoAuthError("Password reset is not available for this account.", 400)
            raise CognitoAuthError("Could not send reset code right now", 503)
        return {"ok": True}

    def confirm_forgot_password(self, email, code, new_password):
        """Confirm password reset with code and set new password."""
        idp = self._idp()
        try:
            idp.confirm_forgot_password(
                ClientId=self.config.COGNITO_CLIENT_ID,
                Username=email,
                ConfirmationCode=code,
                Password=new_password,
            )
        except Exception as exc:
            err = _error_code(exc)
            if err == "CodeMismatchException":
                raise CognitoAuthError("Incorrect reset code", 400)
            if err == "ExpiredCodeException":
                raise CognitoAuthError("Reset code expired. Please request a new one.", 400)
            if err == "InvalidPasswordException":
                raise CognitoAuthError(_error_message(exc) or "Password does not meet requirements", 400)
            if err == "UserNotFoundException":
                raise CognitoAuthError("No account found for this email", 404)
            if err == "LimitExceededException":
                raise CognitoAuthError("Too many attempts. Please wait a moment and try again.", 429)
            raise CognitoAuthError("Could not reset password right now", 503)
        return {"ok": True}

    def login_with_cognito(self, email, password):
        """Authenticate an existing Cognito user. Returns {token, sub}."""
        token = self._initiate_auth(self._idp(), email, password)
        return {"token": token, "sub": self._sub_from_token(token)}

    def google_tokens(self, email, name, role):
        """Ensure a confirmed Cognito user exists for a Google-verified email
        and return a Cognito ID token for them.

        The user gets a random permanent password that is never revealed or
        stored; it exists only so Cognito can issue a standard ID token for a
        user whose real identity was already verified by Google.
        """
        idp = self._idp()
        pool = self.config.COGNITO_USER_POOL_ID
        attrs = [
            {"Name": "email", "Value": email},
            {"Name": "email_verified", "Value": "true"},
            {"Name": "name", "Value": name},
            {"Name": "custom:role", "Value": role},
        ]
        sub = ""
        try:
            resp = idp.admin_create_user(
                UserPoolId=pool,
                Username=email,
                UserAttributes=attrs,
                MessageAction="SUPPRESS",
            )
            sub = _attr((resp.get("User") or {}).get("Attributes"), "sub")
        except Exception as exc:
            if _error_code(exc) != "UsernameExistsException":
                raise CognitoAuthError("Google sign-in could not be completed", 503)
            try:
                existing = idp.admin_get_user(UserPoolId=pool, Username=email)
                sub = _attr(existing.get("UserAttributes"), "sub")
                idp.admin_update_user_attributes(
                    UserPoolId=pool,
                    Username=email,
                    UserAttributes=[
                        {"Name": "name", "Value": name},
                        {"Name": "custom:role", "Value": role},
                    ],
                )
                if existing.get("UserStatus") == "UNCONFIRMED":
                    idp.admin_confirm_sign_up(UserPoolId=pool, Username=email)
            except Exception:
                raise CognitoAuthError("Google sign-in could not be completed", 503)

        try:
            import secrets as _secrets

            one_time = _secrets.token_urlsafe(40) + "!Aa9"
            idp.admin_set_user_password(
                UserPoolId=pool, Username=email, Password=one_time, Permanent=True
            )
            token = self._initiate_auth(idp, email, one_time)
        except CognitoAuthError:
            raise
        except Exception:
            raise CognitoAuthError("Google sign-in could not be completed", 503)

        return {"token": token, "sub": sub or self._sub_from_token(token)}

    def _sub_from_token(self, token):
        try:
            claims = jwt.get_unverified_claims(token) or {}
        except Exception:
            return ""
        return str(claims.get("sub") or "")

    @lru_cache(maxsize=1)
    def _get_jwks(self):
        resp = requests.get(self._jwks_url, timeout=10)
        resp.raise_for_status()
        return resp.json()

    def verify_cognito_token(self, token):
        """Verify a Cognito ID token. Returns user payload or None."""
        try:
            headers = jwt.get_unverified_headers(token)
            jwks = self._get_jwks()
            key = next(
                (k for k in jwks.get("keys", []) if k.get("kid") == headers.get("kid")),
                None,
            )
            if not key:
                # Key rotation: refetch once.
                self._get_jwks.cache_clear()
                jwks = self._get_jwks()
                key = next(
                    (k for k in jwks.get("keys", []) if k.get("kid") == headers.get("kid")),
                    None,
                )
            if not key:
                return None
            payload = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self.config.COGNITO_CLIENT_ID,
                issuer=(
                    f"https://cognito-idp.{self.config.COGNITO_REGION}.amazonaws.com/"
                    f"{self.config.COGNITO_USER_POOL_ID}"
                ),
                options={"verify_at_hash": False},
            )
            # Only accept ID tokens (they carry email/name/custom attributes).
            if payload.get("token_use") != "id":
                return None
            sub = payload.get("sub")
            if not sub:
                return None
            return {
                "sub": sub,
                "email": payload.get("email", ""),
                "role": payload.get("custom:role", "donor"),
                "name": payload.get("name", payload.get("email", "")),
            }
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Unified verify
    # ------------------------------------------------------------------
    def verify_token(self, token):
        if not token:
            return None
        if self.use_cognito:
            return self.verify_cognito_token(token)
        return self.verify_local_token(token)
