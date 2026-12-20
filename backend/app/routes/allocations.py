"""Smart matching & allocation routes."""
from flask import Blueprint, request, jsonify, current_app
from app.validation import clean_text, parse_quantity

allocations_bp = Blueprint("allocations", __name__)


def _current_user():
    auth_header = request.headers.get("Authorization", "")
    token = auth_header.replace("Bearer ", "", 1) if auth_header.startswith("Bearer ") else ""
    payload = current_app.cognito.verify_token(token)
    if not payload:
        return None
    return current_app.user_repo.get(payload.get("sub"))


@allocations_bp.post("/recommend")
def recommend():
    """Intelligent allocation recommendations for a donation."""
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON body required"}), 400

    donation_id = clean_text(data.get("donation_id"), 80)
    if not donation_id:
        return jsonify({"error": "donation_id is required"}), 400

    donation = current_app.donation_repo.get(donation_id)
    if not donation:
        return jsonify({"error": "Donation not found"}), 404
    if donation.get("donor_id") != user["user_id"] and user.get("role") not in ("ngo", "volunteer"):
        return jsonify({"error": "Forbidden"}), 403

    open_requests = current_app.request_repo.get_open()
    recommendations = current_app.matching_engine.recommend(
        donation, open_requests, donor_city=donation.get("city", "")
    )
    return jsonify({"recommendations": recommendations}), 200


@allocations_bp.post("")
def create_allocation():
    """Allocate a donation to an NGO request (donor or system action)."""
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON body required"}), 400

    donation_id = clean_text(data.get("donation_id"), 80)
    request_id = clean_text(data.get("request_id"), 80)

    if not donation_id or not request_id:
        return jsonify({"error": "donation_id and request_id are required"}), 400

    donation = current_app.donation_repo.get(donation_id)
    if not donation:
        return jsonify({"error": "Donation not found"}), 404
    # The donor who owns the donation, any NGO or any volunteer may allocate.
    if donation.get("donor_id") != user["user_id"] and user.get("role") not in ("ngo", "volunteer"):
        return jsonify({"error": "Forbidden"}), 403

    raw_quantity = data.get("quantity")
    if raw_quantity is None or (isinstance(raw_quantity, str) and not raw_quantity.strip()):
        # Blank means "allocate the maximum possible for this request".
        req = current_app.request_repo.get(request_id)
        if not req:
            return jsonify({"error": "Request not found"}), 404
        remaining = max(
            0,
            int(req.get("quantity", 0) or 0)
            - int(req.get("fulfilled_quantity", 0) or 0),
        )
        quantity = min(int(donation.get("quantity", 0) or 0), remaining)
        if quantity < 1:
            return jsonify({"error": "Nothing left to allocate for this request"}), 400
    else:
        quantity = parse_quantity(raw_quantity)
        if quantity is None:
            return jsonify({"error": "quantity must be a positive whole number"}), 400

    result = current_app.allocation_service.create_allocation(
        donation_id, request_id, quantity,
        volunteer_id=user["user_id"] if user.get("role") == "volunteer" else "",
        volunteer_name=user.get("name", "") if user.get("role") == "volunteer" else "",
    )
    if not result.get("ok"):
        return jsonify({"error": result.get("error")}), 400

    return jsonify(result), 201


@allocations_bp.get("")
def list_allocations():
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    allocations = current_app.allocation_repo.list()
    role = user.get("role")
    if role == "donor":
        # Show allocations for donations owned by this donor
        donor_donations = {d["donation_id"] for d in current_app.donation_repo.list() if d.get("donor_id") == user["user_id"]}
        allocations = [a for a in allocations if a.get("donation_id") in donor_donations]
    elif role == "ngo":
        allocations = [a for a in allocations if a.get("request_id") in {
            r["request_id"] for r in current_app.request_repo.list() if r.get("ngo_id") == user["user_id"]
        }]
    # volunteers see all

    return jsonify({"allocations": allocations}), 200