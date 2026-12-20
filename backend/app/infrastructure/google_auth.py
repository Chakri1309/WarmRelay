"""Google Sign-In ID token verification ("Continue with Google").

Verifies a Google-issued ID token (JWT) using Google's public JWKS endpoint
(https://www.googleapis.com/oauth2/v3/certs) and python-jose. No extra
dependencies are needed beyond `requests` and `python-jose`, both of which
are already used by the Cognito client.

Flow:
  1. Frontend redirects to Google's OAuth 2.0 endpoint (response_type=id_token)
     or uses Google Identity Services to obtain an ID token (credential).
  2. Frontend POSTs the credential to /api/auth/google.
  3. This module checks the signature, audience (GOOGLE_CLIENT_ID), issuer,
     expiry and email_verified, then returns a small profile dict.
"""
import logging
import time

GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")

logger = logging.getLogger("warmrelay.google_auth")

# In-memory JWKS cache: {"keys": [...], "expires": epoch seconds}
_certs_cache = {"keys": None, "expires": 0.0}


def _get_certs(force=False):
    """Fetch (and cache for 1 hour) Google's public signing keys."""
    import requests

    now = time.time()
    if not force and _certs_cache["keys"] and now < _certs_cache["expires"]:
        return _certs_cache["keys"]

    try:
        resp = requests.get(GOOGLE_CERTS_URL, timeout=5)
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        logger.warning("Google JWKS fetch failed: %s: %s", type(exc).__name__, exc)
        raise

    keys = data.get("keys", []) or []
    _certs_cache["keys"] = keys
    _certs_cache["expires"] = now + 3600
    return keys


def verify_google_id_token(credential, client_id):
    """Verify a Google ID token and return a profile dict, or None if invalid."""
    if not credential or not client_id:
        logger.warning(
            "Google token verification skipped (credential=%s, client_id=%s)",
            bool(credential), bool(client_id),
        )
        return None

    try:
        from jose import jwt

        headers = jwt.get_unverified_header(credential)
    except Exception as exc:
        logger.warning("Google token header parse failed: %s", exc)
        return None

    kid = headers.get("kid")
    if not kid:
        logger.warning("Google token has no kid header")
        return None

    try:
        keys = _get_certs()
        key = next((k for k in keys if k.get("kid") == kid), None)
        if key is None:
            # Keys rotate occasionally — refresh once and retry.
            keys = _get_certs(force=True)
            key = next((k for k in keys if k.get("kid") == kid), None)
        if key is None:
            logger.warning("No Google JWKS key matches kid=%s", kid)
            return None
        payload = jwt.decode(
            credential,
            key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=GOOGLE_ISSUERS,
            # We only request an ID token (no access token), so at_hash is not
            # applicable. python-jose otherwise rejects tokens that contain it.
            options={"verify_at_hash": False},
        )
    except Exception as exc:
        logger.warning("Google token decode failed: %s: %s", type(exc).__name__, exc)
        return None

    if payload.get("iss") not in GOOGLE_ISSUERS:
        logger.warning("Google token issuer not allowed: %s", payload.get("iss"))
        return None

    email = (payload.get("email") or "").strip().lower()
    if not email or payload.get("email_verified") is not True:
        logger.warning(
            "Google token email missing/unverified: email=%s verified=%r",
            email, payload.get("email_verified"),
        )
        return None

    return {
        "sub": payload.get("sub", ""),
        "email": email,
        "name": payload.get("name") or email.split("@")[0].replace(".", " ").title(),
        "picture": payload.get("picture", ""),
        "nonce": payload.get("nonce"),
    }
