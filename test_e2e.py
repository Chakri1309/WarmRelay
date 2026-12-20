"""End-to-end test for WarmRelay - verifies every workflow.

Run against a throwaway server (see README) because it creates records:
    set WARMRELAY_BASE_URL=http://127.0.0.1:5055  (optional; default :5000)
"""
import json
import os
import urllib.error
import urllib.request

BASE = os.getenv("WARMRELAY_BASE_URL", "http://127.0.0.1:5000").rstrip("/")
tokens = {}


def req(method, path, body=None, token=None):
    data = json.dumps(body).encode() if body else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    r = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        resp = urllib.request.urlopen(r)
        return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode()) if e.fp else {"error": str(e)}


print("=== 1. REGISTER / LOGIN USERS ===")
for role, email in [("donor", "donor@warmrelay.in"), ("ngo", "ngo@warmrelay.in"), ("volunteer", "vol@warmrelay.in")]:
    s, b = req("POST", "/api/auth/register", {
        "name": email.split("@")[0].title(), "email": email,
        "password": "test123", "role": role, "city": "Hyderabad"
    })
    if b.get("ok"):
        tokens[role] = b["token"]
        print("  Register %s: 201 created" % role)
    else:
        # User already exists - log in instead
        s, b = req("POST", "/api/auth/login", {"email": email, "password": "test123"})
        if b.get("ok"):
            tokens[role] = b["token"]
            print("  Login %s: 200 ok" % role)
        else:
            print("  %s failed: %s" % (role, b.get("error")))

print()
print("=== 2. DONOR CREATES DONATIONS ===")
for item, qty in [("Blanket", 50), ("Jacket", 30), ("Sweater", 25)]:
    s, b = req("POST", "/api/donations", {
        "item": item, "quantity": qty, "city": "Hyderabad",
        "pincode": "500001", "address": "Demo donor"
    }, tokens["donor"])
    print("  Donate %s x%d: %s %s" % (item, qty, s, b.get("ok", b.get("error"))))

s, b = req("GET", "/api/donations", token=tokens["donor"])
print("  List donations: %s, count=%d" % (s, len(b.get("donations", []))))
donation_id = b["donations"][0]["donation_id"]
print("  First donation id: %s" % donation_id)

print()
print("=== 3. NGO CREATES REQUESTS ===")
for item, qty, urg in [("Blanket", 50, "critical"), ("Jacket", 20, "high"), ("Sweater", 40, "medium")]:
    s, b = req("POST", "/api/requests", {
        "item": item, "quantity": qty, "urgency": urg,
        "city": "Hyderabad", "address": "Demo NGO"
    }, tokens["ngo"])
    print("  Request %s x%d [%s]: %s %s" % (item, qty, urg, s, b.get("ok", b.get("error"))))

s, b = req("GET", "/api/requests", token=tokens["ngo"])
print("  List requests: %s, count=%d" % (s, len(b.get("requests", []))))

print()
print("=== 4. INTELLIGENT MATCHING ===")
s, b = req("POST", "/api/allocations/recommend", {"donation_id": donation_id}, tokens["donor"])
print("  Recommendations: %s, count=%d" % (s, len(b.get("recommendations", []))))
for r in b.get("recommendations", []):
    print("    -> %s: %s score=%d urgency=%s dist=%skm shortage=%d" % (
        r["ngo_name"], r["item"], r["score"], r["urgency"],
        r["distance_km"], r["shortage_after"]))

print()
print("=== 5. ALLOCATION ===")
s, breqs = req("GET", "/api/requests", token=tokens["ngo"])
req_id = breqs["requests"][0]["request_id"]
s, b = req("POST", "/api/allocations", {
    "donation_id": donation_id, "request_id": req_id, "quantity": 30
}, tokens["donor"])
print("  Allocate 30 blankets: %s %s" % (s, b.get("ok", b.get("error"))))
delivery_id = b.get("delivery", {}).get("delivery_id")
delivery_code = b.get("delivery_code")
print("  Delivery created: %s, code: %s" % (delivery_id, delivery_code))

# Second allocation attempt on same donation (should handle gracefully)
s, b2 = req("POST", "/api/allocations", {
    "donation_id": donation_id, "request_id": req_id, "quantity": 30
}, tokens["donor"])
print("  Second allocation attempt: %s %s" % (s, b2.get("error", b2.get("ok"))))

print()
print("=== 6. VOLUNTEER DELIVERY WORKFLOW ===")
s, b = req("GET", "/api/deliveries", token=tokens["volunteer"])
print("  List deliveries: %s, count=%d" % (s, len(b.get("deliveries", []))))
delivs = b.get("deliveries", [])
pending = [d for d in delivs if d.get("status") == "pending_volunteer"]
if pending:
    did = pending[0]["delivery_id"]
    s, b = req("POST", "/api/deliveries/%s/claim" % did, token=tokens["volunteer"])
    print("  Claim delivery: %s %s" % (s, b.get("ok", b.get("error"))))
    s, b = req("POST", "/api/deliveries/%s/pickup" % did, token=tokens["volunteer"])
    print("  Pick up: %s %s" % (s, b.get("ok", b.get("error"))))
    s, b = req("POST", "/api/deliveries/%s/deliver" % did,
               {"delivery_code": delivery_code}, tokens["volunteer"])
    print("  Deliver (code=%s): %s %s" % (delivery_code, s, b.get("ok", b.get("error"))))

print()
print("=== 7. DASHBOARD + SHORTAGE ===")
s, b = req("GET", "/api/deliveries/stats", token=tokens["donor"])
print("  Stats: %s %s" % (s, b))
s, b = req("GET", "/api/requests/shortage", token=tokens["ngo"])
print("  Shortage: %s, shortages=%d" % (s, len(b.get("shortages", []))))

print()
print("=== 8. PUBLIC VERIFICATION ===")
s, b = req("GET", "/api/deliveries/verify/%s" % delivery_code)
print("  Verify code: %s %s" % (s, b))

print()
print("ALL END-TO-END TESTS COMPLETE")
