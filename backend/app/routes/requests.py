"""NGO supply request routes."""
from flask import Blueprint, request, jsonify, current_app
from app.models.request import Request
from app.models.user import now_iso
from app.validation import clean_text, parse_quantity

requests_bp = Blueprint("requests", __name__)


def _current_user():
    auth_header = request.headers.get("Authorization", "")
    token = auth_header.replace("Bearer ", "", 1) if auth_header.startswith("Bearer ") else ""
    payload = current_app.cognito.verify_token(token)
    if not payload:
        return None
    return current_app.user_repo.get(payload.get("sub"))


@requests_bp.post("")
def create_request():
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if user.get("role") != "ngo":
        return jsonify({"error": "Only NGOs can create supply requests"}), 403

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON body required"}), 400

    item = clean_text(data.get("item"), 100)
    quantity = parse_quantity(data.get("quantity", 0))
    urgency = clean_text(data.get("urgency") or "medium", 20).lower()
    city = clean_text(data.get("city"), 80)
    pincode = clean_text(data.get("pincode"), 12)
    address = clean_text(data.get("address"), 300)

    # Optional coordinates ("use my current location"); 0,0 means not provided.
    try:
        lat = float(data.get("lat") or 0)
        lng = float(data.get("lng") or 0)
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid coordinates"}), 400
    if not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
        return jsonify({"error": "Invalid coordinates"}), 400

    if not item or not city:
        return jsonify({"error": "Item and city are required"}), 400
    if quantity is None:
        return jsonify({"error": "Quantity must be a positive whole number"}), 400
    if urgency not in ("low", "medium", "high", "critical"):
        urgency = "medium"

    req = Request(
        request_id=f"req_{__import__('uuid').uuid4().hex[:12]}",
        ngo_id=user["user_id"],
        ngo_name=user["name"],
        item=item,
        quantity=quantity,
        urgency=urgency,
        city=city,
        pincode=pincode,
        address=address,
        lat=lat,
        lng=lng,
        status="open",
        created_at=now_iso(),
        updated_at=now_iso(),
    )
    current_app.request_repo.create(req.to_dict())

    # Notify matching engine availability
    current_app.notification_service.notify_new_request(
        user["name"], item, quantity, urgency, city
    )

    return jsonify({"ok": True, "request": req.to_dict()}), 201


@requests_bp.get("")
def list_requests():
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    requests = current_app.request_repo.list()
    if user.get("role") == "ngo":
        requests = [r for r in requests if r.get("ngo_id") == user["user_id"]]
    # Donors and volunteers see all open requests for matching awareness
    elif user.get("role") in ("donor", "volunteer"):
        requests = [r for r in requests if r.get("status") in ("open", "partially_fulfilled")]

    return jsonify({"requests": requests}), 200


@requests_bp.get("/<request_id>")
def get_request(request_id):
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    req = current_app.request_repo.get(request_id)
    if not req:
        return jsonify({"error": "Request not found"}), 404
    return jsonify({"request": req}), 200


@requests_bp.delete("/<request_id>")
def delete_request(request_id):
    """The NGO that created a request may delete it."""
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    req = current_app.request_repo.get(request_id)
    if not req:
        return jsonify({"error": "Request not found"}), 404
    if user.get("role") != "ngo" or req.get("ngo_id") != user["user_id"]:
        return jsonify({"error": "Forbidden"}), 403
    current_app.request_repo.delete(request_id)
    return jsonify({"ok": True}), 200


@requests_bp.patch("/<request_id>")
def set_request_status(request_id):
    """The request's owner can mark it as completed (or closed)."""
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    req = current_app.request_repo.get(request_id)
    if not req:
        return jsonify({"error": "Request not found"}), 404
    if user.get("role") != "ngo" or req.get("ngo_id") != user["user_id"]:
        return jsonify({"error": "Forbidden"}), 403
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    status = str(data.get("status") or "completed").strip()
    if status not in ("completed", "closed"):
        return jsonify({"error": "Status must be 'completed' or 'closed'"}), 400
    req["status"] = status
    req["updated_at"] = now_iso()
    changes = {"status": status, "updated_at": req["updated_at"]}
    if status == "completed":
        # A completed request counts as fully fulfilled.
        req["fulfilled_quantity"] = max(
            int(req.get("fulfilled_quantity", 0) or 0),
            int(req.get("quantity", 0) or 0),
        )
        changes["fulfilled_quantity"] = req["fulfilled_quantity"]
    updated = current_app.request_repo.update(request_id, changes)
    if not updated:
        return jsonify({"error": "Request not found"}), 404
    return jsonify({"ok": True, "request": updated}), 200


@requests_bp.get("/shortage")
def shortage_report():
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    report = current_app.matching_engine.shortage_report()
    return jsonify({"shortages": report}), 200