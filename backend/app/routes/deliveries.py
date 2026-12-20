"""Delivery routes - volunteer assignment and delivery verification."""
from flask import Blueprint, request, jsonify, current_app

deliveries_bp = Blueprint("deliveries", __name__)


def _current_user():
    auth_header = request.headers.get("Authorization", "")
    token = auth_header.replace("Bearer ", "", 1) if auth_header.startswith("Bearer ") else ""
    payload = current_app.cognito.verify_token(token)
    if not payload:
        return None
    return current_app.user_repo.get(payload.get("sub"))


@deliveries_bp.get("")
def list_deliveries():
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    deliveries = current_app.delivery_repo.list()
    role = user.get("role")
    if role == "volunteer":
        # Volunteers see deliveries assigned to them PLUS unclaimed pending ones
        deliveries = [
            d for d in deliveries
            if d.get("volunteer_id") == user["user_id"]
            or d.get("status") == "pending_volunteer"
        ]
    return jsonify({"deliveries": deliveries}), 200


@deliveries_bp.post("/<delivery_id>/claim")
def claim_delivery(delivery_id):
    """Volunteer claims a delivery assignment."""
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if user.get("role") != "volunteer":
        return jsonify({"error": "Only volunteers can claim deliveries"}), 403

    result = current_app.allocation_service.claim_delivery(
        delivery_id, user["user_id"], user.get("name", "")
    )
    if not result.get("ok"):
        return jsonify({"error": result.get("error")}), 400

    # Notify volunteer (SNS)
    delivery = result.get("delivery", {})
    alloc = (
        current_app.allocation_repo.get(delivery.get("allocation_id"))
        if delivery else None
    )
    donation = (
        current_app.donation_repo.get(alloc.get("donation_id")) if alloc else None
    )
    current_app.notification_service.notify_delivery_assigned(
        user.get("name", ""), delivery.get("delivery_code", ""),
        (donation or {}).get("item", "supplies"),
        int((alloc or {}).get("quantity", 0) or 0),
    )
    return jsonify(result), 200


@deliveries_bp.post("/<delivery_id>/pickup")
def mark_picked_up(delivery_id):
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if user.get("role") != "volunteer":
        return jsonify({"error": "Only volunteers can update delivery status"}), 403

    delivery = current_app.delivery_repo.get(delivery_id)
    if not delivery or delivery.get("volunteer_id") != user["user_id"]:
        return jsonify({"error": "Delivery not found or not assigned to you"}), 404

    result = current_app.allocation_service.mark_picked_up(delivery_id)
    if not result.get("ok"):
        return jsonify({"error": result.get("error")}), 400
    return jsonify(result), 200


@deliveries_bp.post("/<delivery_id>/deliver")
def mark_delivered(delivery_id):
    """Confirm delivery with the unique delivery code."""
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if user.get("role") != "volunteer":
        return jsonify({"error": "Only volunteers can confirm delivery"}), 403

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    delivery_code = str(data.get("delivery_code") or "").strip()
    if not delivery_code:
        return jsonify({"error": "delivery_code is required"}), 400

    delivery = current_app.delivery_repo.get(delivery_id)
    if not delivery or delivery.get("volunteer_id") != user["user_id"]:
        return jsonify({"error": "Delivery not found or not assigned to you"}), 404

    result = current_app.allocation_service.mark_delivered(delivery_id, delivery_code)
    if not result.get("ok"):
        return jsonify({"error": result.get("error")}), 400

    # Notify donor of confirmation
    alloc = current_app.allocation_repo.get(delivery.get("allocation_id"))
    donation = current_app.donation_repo.get(alloc.get("donation_id")) if alloc else None
    request_ = current_app.request_repo.get(delivery.get("request_id")) if delivery else None
    if donation and request_:
        current_app.notification_service.notify_delivery_confirmed(
            donation.get("donor_name", "Donor"),
            donation.get("item", "supplies"),
            int((alloc or {}).get("quantity", 0) or 0),
            request_.get("ngo_name", "NGO"),
        )
    return jsonify(result), 200


@deliveries_bp.get("/verify/<delivery_code>")
def verify_code(delivery_code):
    """Public verification endpoint - shelter checks delivery code authenticity."""
    delivery = current_app.delivery_repo.get_by_code(delivery_code)
    if not delivery:
        return jsonify({"valid": False, "error": "Invalid delivery code"}), 404
    return jsonify({
        "valid": True,
        "delivery_id": delivery.get("delivery_id"),
        "status": delivery.get("status"),
        "volunteer_name": delivery.get("volunteer_name"),
    }), 200


@deliveries_bp.get("/stats")
def stats():
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    return jsonify(current_app.allocation_service.get_stats()), 200