"""Donation routes."""
from flask import Blueprint, request, jsonify, current_app
from app.models.donation import Donation
from app.models.user import now_iso
from app.validation import clean_text, parse_quantity

donations_bp = Blueprint("donations", __name__)


def _current_user():
    auth_header = request.headers.get("Authorization", "")
    token = auth_header.replace("Bearer ", "", 1) if auth_header.startswith("Bearer ") else ""
    payload = current_app.cognito.verify_token(token)
    if not payload:
        return None
    return current_app.user_repo.get(payload.get("sub"))


@donations_bp.post("")
def create_donation():
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if user.get("role") != "donor":
        return jsonify({"error": "Only donors can create donations"}), 403

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON body required"}), 400

    item = clean_text(data.get("item"), 100)
    quantity = parse_quantity(data.get("quantity", 0))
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

    donation = Donation(
        donation_id=f"don_{__import__('uuid').uuid4().hex[:12]}",
        donor_id=user["user_id"],
        donor_name=user["name"],
        item=item,
        quantity=quantity,
        city=city,
        pincode=pincode,
        address=address,
        lat=lat,
        lng=lng,
        status="available",
        created_at=now_iso(),
        updated_at=now_iso(),
    )
    current_app.donation_repo.create(donation.to_dict())
    return jsonify({"ok": True, "donation": donation.to_dict()}), 201


@donations_bp.get("")
def list_donations():
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    item_type = request.args.get("item")
    city = request.args.get("city")
    available_only = request.args.get("available", "true").lower() == "true"

    donations = current_app.donation_repo.list()
    if available_only:
        donations = [d for d in donations if d.get("status") == "available"]
    if item_type:
        donations = [d for d in donations if d.get("item", "").lower() == item_type.lower()]
    if city:
        donations = [d for d in donations if d.get("city", "").lower() == city.lower()]

    # Donors see their own; NGOs/volunteers see all available
    if user.get("role") == "donor":
        donations = [d for d in donations if d.get("donor_id") == user["user_id"]]

    return jsonify({"donations": donations}), 200


@donations_bp.get("/<donation_id>")
def get_donation(donation_id):
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    donation = current_app.donation_repo.get(donation_id)
    if not donation:
        return jsonify({"error": "Donation not found"}), 404
    return jsonify({"donation": donation}), 200


@donations_bp.delete("/<donation_id>")
def delete_donation(donation_id):
    user = _current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    donation = current_app.donation_repo.get(donation_id)
    if not donation:
        return jsonify({"error": "Donation not found"}), 404
    if donation.get("donor_id") != user["user_id"] and user.get("role") not in ("ngo",):
        return jsonify({"error": "Forbidden"}), 403

    current_app.donation_repo.delete(donation_id)
    return jsonify({"ok": True}), 200