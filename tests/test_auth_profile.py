"""Reliability tests for auth, optional profile fields and no fake data.

Run from the backend folder:
    python -m pytest tests -q
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))


@pytest.fixture()
def app(tmp_path, monkeypatch):
    data_dir = tmp_path / "local_data"
    monkeypatch.setenv("LOCAL_DATA_DIR", str(data_dir))
    monkeypatch.setenv("USE_LOCAL_STORAGE", "true")
    monkeypatch.setenv("USE_COGNITO", "false")
    monkeypatch.setenv("USE_S3", "false")
    monkeypatch.setenv("USE_SNS", "false")

    from app import create_app

    application = create_app()
    application.config.update(TESTING=True)
    application.config["GOOGLE_CLIENT_ID"] = ""
    application.config["GOOGLE_DEMO_MODE"] = True
    application.data_dir = data_dir
    return application


@pytest.fixture()
def client(app):
    return app.test_client()


def _register(client, email="donor@example.com", password="secret123", **extra):
    body = {
        "name": "Test Donor",
        "email": email,
        "password": password,
        "role": "donor",
        **extra,
    }
    return client.post("/api/auth/register", json=body)


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _read_table(app, name):
    path = os.path.join(app.data_dir, f"{name}.json")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# Registration: optional fields, validation, no fake data
# ---------------------------------------------------------------------------
def test_register_without_optional_fields_stores_no_fake_data(app, client):
    r = _register(client)
    assert r.status_code == 201
    body = r.get_json()
    assert body["ok"] is True
    user = body["user"]

    # Mobile / address / city / pincode are optional and stay empty.
    assert user["phone"] == ""
    assert user["address"] == ""
    assert user["city"] == ""
    assert user["pincode"] == ""
    assert user["organization"] == ""
    # Secrets never leave the server.
    assert "password_hash" not in body["user"]

    # Nothing is seeded: no donations, requests, deliveries or notifications.
    for table in ("donations", "requests", "deliveries", "notifications"):
        assert _read_table(app, table) == [], f"{table} should be empty"

    # Password is hashed on disk, never stored in clear text.
    stored = _read_table(app, "users")[0]
    assert stored["password_hash"] and stored["password_hash"] != "secret123"
    assert "password" not in stored

    # No invented city for a Google-style fresh account either.
    assert all(u.get("city", "") == "" for u in _read_table(app, "users"))


def test_register_validates_input(client):
    bad_bodies = [
        {"name": "A", "email": "not-an-email", "password": "secret123"},
        {"name": "A", "email": "a@example.com", "password": "123"},
        {"name": "", "email": "a@example.com", "password": "secret123"},
        {"name": "A", "email": "a@example.com", "password": "secret123", "role": "admin"},
        {"name": "A", "email": "a@example.com", "password": "secret123", "phone": "abc"},
        {"name": "A", "email": "a@example.com", "password": "secret123", "phone": "12"},
        {"name": "A", "email": "a@example.com", "password": "secret123", "pincode": "123"},
    ]
    for body in bad_bodies:
        r = client.post("/api/auth/register", json=body)
        assert r.status_code == 400, f"expected 400 for {body}, got {r.status_code}"
        assert "error" in r.get_json()

    # Valid optional phone variants are accepted.
    for i, phone in enumerate(("+91 98765 43210", "9876543210", "98765-43210")):
        r = _register(client, email=f"phone{i}@example.com", phone=phone)
        assert r.status_code == 201, r.get_json()

    # Duplicate email rejected.
    assert _register(client, email="dup@example.com").status_code == 201
    assert _register(client, email="dup@example.com").status_code == 409


def test_register_supplied_optional_fields_are_kept(client):
    r = _register(
        client,
        phone="+91 98765 43210",
        address="Flat 2, Banjara Hills",
        city="Hyderabad",
        pincode="500034",
    )
    assert r.status_code == 201
    user = r.get_json()["user"]
    assert user["phone"] == "+91 98765 43210"
    assert user["address"] == "Flat 2, Banjara Hills"
    assert user["city"] == "Hyderabad"
    assert user["pincode"] == "500034"


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------
def test_login_checks_password(client):
    assert _register(client, email="login@example.com", password="secret123").status_code == 201

    assert client.post(
        "/api/auth/login", json={"email": "login@example.com", "password": "wrong"}
    ).status_code == 401

    r = client.post("/api/auth/login", json={"email": "login@example.com", "password": "secret123"})
    assert r.status_code == 200
    body = r.get_json()
    assert body["ok"] and body["token"]
    assert "password_hash" not in body["user"]

    # /me restores the session and strips secrets.
    me = client.get("/api/auth/me", headers=_auth(body["token"]))
    assert me.status_code == 200
    assert "password_hash" not in me.get_json()["user"]


# ---------------------------------------------------------------------------
# Profile update: optional fields can be added, changed and cleared
# ---------------------------------------------------------------------------
def test_profile_update_and_clear(client):
    token = _register(client).get_json()["token"]

    # Unauthenticated rejected.
    assert client.put("/api/auth/profile", json={"phone": "9876543210"}).status_code == 401

    # Add optional details.
    r = client.put(
        "/api/auth/profile",
        json={
            "name": "Test Donor",
            "phone": "+91 98765 43210",
            "address": "Near Metro, Ameerpet",
            "city": "Hyderabad",
            "pincode": "500016",
            "organization": "Helping Hands",
            "role": "volunteer",  # ignored: role/email are immutable here
            "email": "hacked@example.com",
        },
        headers=_auth(token),
    )
    assert r.status_code == 200
    user = r.get_json()["user"]
    assert user["phone"] == "+91 98765 43210"
    assert user["address"] == "Near Metro, Ameerpet"
    assert user["city"] == "Hyderabad"
    assert user["pincode"] == "500016"
    assert user["organization"] == "Helping Hands"
    assert user["role"] == "donor"
    assert user["email"] == "donor@example.com"
    assert "password_hash" not in user

    # Invalid phone/pincode/name rejected, nothing partially saved.
    for bad in ({"phone": "abc"}, {"pincode": "12"}, {"name": "   "}):
        r = client.patch("/api/auth/profile", json=bad, headers=_auth(token))
        assert r.status_code == 400, bad
    me = client.get("/api/auth/me", headers=_auth(token)).get_json()["user"]
    assert me["phone"] == "+91 98765 43210"

    # Clear everything optional: donors can stay private again.
    r = client.put(
        "/api/auth/profile",
        json={"name": "Test Donor", "phone": "", "address": "", "city": "", "pincode": "", "organization": ""},
        headers=_auth(token),
    )
    assert r.status_code == 200
    cleared = r.get_json()["user"]
    for field in ("phone", "address", "city", "pincode", "organization"):
        assert cleared[field] == "", field

    # Only sending the fields you want to change leaves the rest untouched.
    client.patch("/api/auth/profile", json={"city": "Hyderabad"}, headers=_auth(token))
    r = client.patch("/api/auth/profile", json={"phone": "9876500000"}, headers=_auth(token))
    assert r.get_json()["user"]["city"] == "Hyderabad"


# ---------------------------------------------------------------------------
# Continue with Google: never invent profile fields, keep explicit ones only
# ---------------------------------------------------------------------------
def test_google_demo_does_not_invent_profile_fields(client):
    r = client.post(
        "/api/auth/google",
        json={"demo": True, "email": "new.google@example.com", "name": "New Google", "role": "donor"},
    )
    assert r.status_code == 201, r.get_json()
    user = r.get_json()["user"]
    assert user["auth_provider"] == "google_demo"
    assert user["city"] == ""
    assert user["address"] == ""
    assert user["phone"] == ""
    assert user["pincode"] == ""


def test_google_demo_keeps_only_explicit_optional_fields(client):
    r = client.post(
        "/api/auth/google",
        json={
            "demo": True,
            "email": "typed.google@example.com",
            "name": "Typed Google",
            "role": "donor",
            "phone": "+91 90000 00000",
            "address": "Only what I typed",
            "city": "Hyderabad",
        },
    )
    assert r.status_code == 201
    user = r.get_json()["user"]
    assert user["phone"] == "+91 90000 00000"
    assert user["address"] == "Only what I typed"
    assert user["city"] == "Hyderabad"
    assert user["organization"] == ""
    assert user["pincode"] == ""

    # Signing in again without optional fields must not erase or add anything.
    r2 = client.post(
        "/api/auth/google",
        json={"demo": True, "email": "typed.google@example.com", "name": "Ignored Name", "role": "ngo"},
    )
    assert r2.status_code in (200, 201)
    again = r2.get_json()["user"]
    assert r2.get_json().get("created") in (False, None)
    assert again["phone"] == "+91 90000 00000"
    # The Google flow asked which role the user is joining as, so an
    # explicitly chosen role is honoured for existing accounts too.
    assert again["role"] == "ngo"
    assert again["auth_provider"] == "google_demo"


def test_google_real_flow_does_not_invent_fields(app, client, monkeypatch):
    app.config["GOOGLE_CLIENT_ID"] = "test-client.apps.googleusercontent.com"
    app.config["GOOGLE_DEMO_MODE"] = False
    import app.infrastructure.google_auth as google_auth

    profiles = {
        "good-token": {
            "sub": "1234567890",
            "email": "real.google@example.com",
            "name": "Real Google",
            "nonce": "nonce-1",
            "picture": "",
        },
    }
    monkeypatch.setattr(
        google_auth, "verify_google_id_token", lambda credential, client_id: profiles.get(credential)
    )

    # Demo mode is disabled once a real client ID is configured.
    demo = client.post("/api/auth/google", json={"demo": True, "email": "x@example.com"})
    assert demo.status_code == 400

    # Nonce mismatch rejected.
    bad = client.post(
        "/api/auth/google",
        json={"credential": "good-token", "nonce": "wrong"},
    )
    assert bad.status_code == 401

    # Invalid token rejected.
    invalid = client.post("/api/auth/google", json={"credential": "bad-token", "nonce": "nonce-1"})
    assert invalid.status_code == 401

    # Valid token -> account created with only Google-supplied data.
    ok = client.post(
        "/api/auth/google",
        json={"credential": "good-token", "nonce": "nonce-1"},
    )
    assert ok.status_code == 201, ok.get_json()
    user = ok.get_json()["user"]
    assert user["auth_provider"] == "google"
    assert user["email"] == "real.google@example.com"
    assert user["name"] == "Real Google"
    assert user["city"] == ""
    assert user["address"] == ""
    assert user["phone"] == ""
    assert len(_read_table(app, "donations")) == 0

    # Optional fields explicitly posted with the Google sign-in are saved.
    ok2 = client.post(
        "/api/auth/google",
        json={
            "credential": "good-token",
            "nonce": "nonce-1",
            "phone": "9876543210",
            "address": "Shared on purpose",
        },
    )
    assert ok2.status_code == 200
    u2 = ok2.get_json()["user"]
    assert u2["phone"] == "9876543210"
    assert u2["address"] == "Shared on purpose"
    assert u2["city"] == ""


# ---------------------------------------------------------------------------
# Requests: the submitting NGO can delete the request or mark it completed
# Donations: recorded with the donor's name; custom item names are allowed
# ---------------------------------------------------------------------------
def _register_ngo(client, email="ngo@example.com"):
    r = client.post(
        "/api/auth/register",
        json={"name": "Test NGO", "email": email, "password": "secret123", "role": "ngo"},
    )
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def test_ngo_can_create_request_then_mark_completed_and_delete(client):
    ngo = _register_ngo(client)
    headers = _auth(ngo["token"])

    r = client.post(
        "/api/requests",
        json={
            "item": "Blanket",
            "quantity": 5,
            "urgency": "high",
            "city": "Hyderabad",
            "address": "Shelter Home",
        },
        headers=headers,
    )
    assert r.status_code == 201, r.get_json()
    req = r.get_json()["request"]
    rid = req["request_id"]

    # Owner can mark the request as completed.
    r = client.patch(f"/api/requests/{rid}", json={"status": "completed"}, headers=headers)
    assert r.status_code == 200, r.get_json()
    completed = r.get_json()["request"]
    assert completed["status"] == "completed"
    # A completed request counts as fully fulfilled.
    assert completed["fulfilled_quantity"] == completed["quantity"]

    # After completion it is no longer open.
    r = client.get("/api/requests", headers=headers)
    requests = r.get_json()["requests"]
    assert all(x["status"] != "open" for x in requests)

    # Owner can delete the request.
    r = client.delete(f"/api/requests/{rid}", headers=headers)
    assert r.status_code == 200
    r = client.get("/api/requests", headers=headers)
    assert all(x["request_id"] != rid for x in r.get_json()["requests"])


def test_only_request_owner_can_delete_or_complete(client):
    ngo1 = _register_ngo(client, email="ngo_one@example.com")
    ngo2 = _register_ngo(client, email="ngo_two@example.com")
    donor = _register(client, email="donor_act@example.com")

    r = client.post(
        "/api/requests",
        json={"item": "Jacket", "quantity": 2, "city": "Hyderabad", "address": "Shelter"},
        headers=_auth(ngo1["token"]),
    )
    assert r.status_code == 201
    rid = r.get_json()["request"]["request_id"]

    # Another NGO cannot complete or delete.
    h2 = _auth(ngo2["token"])
    r = client.patch(f"/api/requests/{rid}", json={"status": "completed"}, headers=h2)
    assert r.status_code == 403
    r = client.delete(f"/api/requests/{rid}", headers=h2)
    assert r.status_code == 403

    # A donor cannot complete or delete.
    hd = _auth(donor.get_json()["token"])
    r = client.patch(f"/api/requests/{rid}", json={"status": "completed"}, headers=hd)
    assert r.status_code == 403
    r = client.delete(f"/api/requests/{rid}", headers=hd)
    assert r.status_code == 403

    # Missing request -> 404.
    r = client.delete("/api/requests/req_missing", headers=_auth(ngo1["token"]))
    assert r.status_code == 404


def test_donation_records_donor_name_and_custom_item(client):
    r = _register(client, email="donor_item@example.com")
    headers = _auth(r.get_json()["token"])

    # "Other" is chosen in the UI; here the custom item name is sent directly.
    r = client.post(
        "/api/donations",
        json={
            "item": "Diapers",
            "quantity": 3,
            "city": "Hyderabad",
            "address": "Near Charminar",
        },
        headers=headers,
    )
    assert r.status_code == 201, r.get_json()
    d = r.get_json()["donation"]
    assert d["donor_name"] == "Test Donor"
    assert d["item"] == "Diapers"
    assert d["quantity"] == 3
    assert d["status"] == "available"


# ---------------------------------------------------------------------------
# Hardening: malformed input, signed sessions, allocation ownership/atomicity
# ---------------------------------------------------------------------------
def test_rejects_non_object_json_bodies(client):
    r = client.post("/api/auth/register", json=["not", "an", "object"])
    assert r.status_code == 400
    assert "error" in r.get_json()

    token = _register(client, email="json_body@example.com").get_json()["token"]
    r = client.post("/api/donations", json=["x"], headers=_auth(token))
    assert r.status_code == 400
    r = client.put("/api/auth/profile", json=["x"], headers=_auth(token))
    assert r.status_code == 400
    r = client.post("/api/requests", json="text", headers=_auth(token))
    assert r.status_code in (400, 403)


def test_invalid_quantities_rejected_without_500(client):
    donor = _register(client, email="qty@example.com").get_json()["token"]
    for bad in ("abc", 0, -1, 1.5, True, 10 ** 9):
        r = client.post(
            "/api/donations",
            json={"item": "Blanket", "quantity": bad, "city": "Hyderabad"},
            headers=_auth(donor),
        )
        assert r.status_code == 400, bad
        assert "error" in r.get_json()


def test_logout_revokes_and_tampered_tokens_are_rejected(client):
    token = _register(client, email="sessions@example.com").get_json()["token"]
    assert client.get("/api/auth/me", headers=_auth(token)).status_code == 200

    # Signed token: flipping a character must invalidate it.
    tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    assert client.get("/api/auth/me", headers=_auth(tampered)).status_code == 401
    # Legacy random UUID tokens are no longer accepted.
    assert client.get(
        "/api/auth/me", headers=_auth("12345678-1234-1234-1234-123456789abc")
    ).status_code == 401

    assert client.post("/api/auth/logout", headers=_auth(token)).status_code == 200
    assert client.get("/api/auth/me", headers=_auth(token)).status_code == 401


def test_allocation_requires_ownership_and_reserves_atomically(app, client):
    donor = _register(client, email="alloc_donor@example.com").get_json()["token"]
    other_donor = _register(client, email="alloc_other@example.com").get_json()["token"]
    ngo = _register_ngo(client, email="alloc_ngo@example.com")

    r = client.post(
        "/api/donations",
        json={"item": "Blanket", "quantity": 50, "city": "Hyderabad"},
        headers=_auth(donor),
    )
    donation_id = r.get_json()["donation"]["donation_id"]
    r = client.post(
        "/api/requests",
        json={"item": "Blanket", "quantity": 30, "urgency": "high", "city": "Hyderabad"},
        headers=_auth(ngo["token"]),
    )
    request_id = r.get_json()["request"]["request_id"]

    # A different donor cannot allocate someone else's donation.
    r = client.post(
        "/api/allocations",
        json={"donation_id": donation_id, "request_id": request_id, "quantity": 10},
        headers=_auth(other_donor),
    )
    assert r.status_code == 403

    # A volunteer may allocate. Blank quantity = maximum possible (min(50, 30)).
    volunteer = _register_role(client, "alloc_vol@example.com", "volunteer")
    r = client.post(
        "/api/allocations",
        json={"donation_id": donation_id, "request_id": request_id},
        headers=_auth(volunteer["token"]),
    )
    assert r.status_code == 201, r.get_json()
    body = r.get_json()
    assert body["allocation"]["quantity"] == 30
    assert body["delivery"]["delivery_code"].startswith("WR")
    assert body["delivery"]["volunteer_id"] == volunteer["user"]["user_id"]

    # Local conditional update must decrement quantity and mark reserved.
    stored = _read_table(app, "donations")[0]
    assert stored["status"] == "reserved"
    assert stored["quantity"] == 20

    # A second allocation against the same donation is rejected; nothing changes.
    r = client.post(
        "/api/allocations",
        json={"donation_id": donation_id, "request_id": request_id, "quantity": 10},
        headers=_auth(ngo["token"]),
    )
    assert r.status_code == 400
    stored = _read_table(app, "donations")[0]
    assert stored["quantity"] == 20 and stored["status"] == "reserved"

    # Allocating more than the request still needs is rejected too.
    r = client.post(
        "/api/requests",
        json={"item": "Blanket", "quantity": 30, "urgency": "high", "city": "Hyderabad"},
        headers=_auth(ngo["token"]),
    )
    open_request_id = r.get_json()["request"]["request_id"]
    r = client.post(
        "/api/donations",
        json={"item": "Blanket", "quantity": 100, "city": "Hyderabad"},
        headers=_auth(donor),
    )
    donation2 = r.get_json()["donation"]["donation_id"]
    r = client.post(
        "/api/allocations",
        json={"donation_id": donation2, "request_id": open_request_id, "quantity": 40},
        headers=_auth(donor),
    )
    assert r.status_code == 400
    assert "still needs" in r.get_json()["error"]
    # Donation 2 was not reserved by the rejected allocation.
    stored2 = [d for d in _read_table(app, "donations") if d["donation_id"] == donation2][0]
    assert stored2["status"] == "available" and stored2["quantity"] == 100


def _register_role(client, email, role):
    r = client.post(
        "/api/auth/register",
        json={"name": role.title(), "email": email, "password": "secret123", "role": role},
    )
    assert r.status_code == 201, r.get_json()
    return r.get_json()
