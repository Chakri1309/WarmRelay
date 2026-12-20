"""Intelligent matching engine.

Recommends how available donations should be allocated to open NGO requests.
No LLM is used: a transparent, explainable scoring algorithm considers
urgency, quantity, distance, existing allocations, and fair distribution.

This is WarmRelay's standout feature - Need-to-Delivery Intelligence.
"""
from typing import Dict, List, Tuple

from app.models.donation import Donation
from app.models.request import Request


# Urgency weights: higher = more priority
URGENCY_WEIGHTS = {
    "critical": 40,
    "high": 30,
    "medium": 20,
    "low": 10,
}

# Distance bands (km): closer = higher score
DISTANCE_WEIGHTS = [
    (0, 3, 25),
    (3, 8, 15),
    (8, 15, 8),
    (15, float("inf"), 2),
]


def _urgency_score(urgency: str) -> int:
    return URGENCY_WEIGHTS.get((urgency or "medium").lower(), 20)


def _distance_score(distance_km: float) -> int:
    for low, high, score in DISTANCE_WEIGHTS:
        if low <= distance_km < high:
            return score
    return 0


def _haversine_km(lat1, lon1, lat2, lon2) -> float:
    """Approximate distance between two points. If coordinates missing,
    fall back to a city-based estimate."""
    if None in (lat1, lon1, lat2, lon2):
        return _city_distance_estimate(lat1, lat2)
    import math
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = (math.sin(dp / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return 2 * R * math.asin(math.sqrt(a))


def _city_distance_estimate(city_a, city_b) -> float:
    """Simple city-based distance estimate for Indian pilot cities."""
    cities = {
        "hyderabad": (17.3850, 78.4867),
        "delhi": (28.6139, 77.2090),
        "mumbai": (19.0760, 72.8777),
        "bangalore": (12.9716, 77.5946),
        "chennai": (13.0827, 80.2707),
        "kolkata": (22.5726, 88.3639),
        "pune": (18.5204, 73.8567),
    }
    a = cities.get((city_a or "").lower())
    b = cities.get((city_b or "").lower())
    if a and b:
        return _haversine_km(a[0], a[1], b[0], b[1])
    return 50.0  # default unknown distance


class MatchingEngine:
    def __init__(self, donation_repo, request_repo, allocation_repo):
        self.donation_repo = donation_repo
        self.request_repo = request_repo
        self.allocation_repo = allocation_repo

    def recommend(self, donation, requests, donor_city: str = "", max_results: int = 5):
        """Score each open request for a given donation.

        Returns a sorted list of recommendation dicts.
        """
        available_qty = int(donation.get("quantity", 0))
        if available_qty <= 0:
            return []

        # Existing allocations per request (to avoid over-fulfilling)
        allocated_by_request = {}
        for alloc in self.allocation_repo.list():
            rid = alloc.get("request_id")
            allocated_by_request[rid] = allocated_by_request.get(rid, 0) + int(alloc.get("quantity", 0))

        recommendations = []
        for req in requests:
            if req.get("status") not in ("open", "partially_fulfilled"):
                continue
            needed = int(req.get("quantity", 0)) - int(allocated_by_request.get(req.get("request_id"), 0))
            if needed <= 0:
                continue

            distance = _city_distance_estimate(donor_city, req.get("city", ""))
            score = _urgency_score(req.get("urgency", "medium"))
            score += _distance_score(distance)

            # Fair distribution: boost underserved requests (high remaining % of total)
            total_qty = int(req.get("quantity", 0))
            if total_qty > 0:
                remaining_ratio = needed / total_qty
                if remaining_ratio > 0.7:
                    score += 15  # underserved boost
                elif remaining_ratio < 0.3:
                    score -= 10  # mostly fulfilled, deprioritise

            alloc_qty = min(available_qty, needed)
            recommendations.append({
                "request_id": req.get("request_id"),
                "ngo_name": req.get("ngo_name"),
                "item": req.get("item"),
                "needed": needed,
                "recommended_quantity": alloc_qty,
                "urgency": req.get("urgency"),
                "distance_km": round(distance, 1),
                "score": score,
                "shortage_after": max(0, needed - alloc_qty),
            })

        recommendations.sort(key=lambda x: x["score"], reverse=True)
        return recommendations[:max_results]

    def allocate_to_requests(self, donation_id: str, quantity: int,
                             request_ids: list) -> list:
        """Greedy allocation of a donation across multiple requests,
        ordered by score. Returns list of allocation proposals."""
        donation = self.donation_repo.get(donation_id)
        if not donation:
            return []
        open_requests = self.request_repo.get_open()
        recs = self.recommend(donation, open_requests, donor_city=donation.get("city", ""))

        # Filter to requested IDs if provided
        if request_ids:
            recs = [r for r in recs if r["request_id"] in request_ids]

        proposals = []
        remaining = quantity
        for rec in recs:
            if remaining <= 0:
                break
            give = min(remaining, rec["needed"], rec["recommended_quantity"])
            if give <= 0:
                continue
            proposals.append({
                "request_id": rec["request_id"],
                "ngo_name": rec["ngo_name"],
                "quantity": give,
                "score": rec["score"],
                "urgency": rec["urgency"],
                "distance_km": rec["distance_km"],
            })
            remaining -= give
        return proposals

    def shortage_report(self) -> list:
        """Identify unmet needs (shortage) for each open request."""
        report = []
        allocations_by_request = {}
        for alloc in self.allocation_repo.list():
            rid = alloc.get("request_id")
            allocations_by_request[rid] = allocations_by_request.get(rid, 0) + int(alloc.get("quantity", 0))

        for req in self.request_repo.get_open():
            needed = int(req.get("quantity", 0)) - int(allocations_by_request.get(req.get("request_id"), 0))
            if needed > 0:
                report.append({
                    "request_id": req.get("request_id"),
                    "ngo_name": req.get("ngo_name"),
                    "item": req.get("item"),
                    "total_required": int(req.get("quantity", 0)),
                    "fulfilled": int(allocations_by_request.get(req.get("request_id"), 0)),
                    "shortage": needed,
                    "urgency": req.get("urgency"),
                    "city": req.get("city"),
                })
        # Sort: critical first, then by shortage descending
        urgency_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        report.sort(key=lambda x: (urgency_order.get(x["urgency"], 4), -x["shortage"]))
        return report