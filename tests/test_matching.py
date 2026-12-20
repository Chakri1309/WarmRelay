"""Tests for the intelligent matching engine."""
import sys, os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from app.services.matching_engine import MatchingEngine


class FakeRepo:
    def __init__(self, items):
        self._items = items
    def list(self):
        return list(self._items)
    def get_open(self):
        return [i for i in self._items if i.get("status") in ("open", "partially_fulfilled")]
    def by_request(self, request_id):
        return [i for i in self._items if i.get("request_id") == request_id]


def test_recommend_ranks_critical_higher():
    donations = []
    requests = [
        {"request_id": "r1", "ngo_name": "NGO A", "item": "Blanket",
         "quantity": 30, "urgency": "critical", "city": "Hyderabad", "status": "open",
         "fulfilled_quantity": 0},
        {"request_id": "r2", "ngo_name": "NGO B", "item": "Blanket",
         "quantity": 20, "urgency": "low", "city": "Hyderabad", "status": "open",
         "fulfilled_quantity": 0},
    ]
    allocations = []
    engine = MatchingEngine(FakeRepo(donations), FakeRepo(requests), FakeRepo(allocations))

    donation = {"donation_id": "d1", "quantity": 50, "city": "Hyderabad"}
    recs = engine.recommend(donation, requests, donor_city="Hyderabad")
    assert len(recs) == 2
    assert recs[0]["request_id"] == "r1"   # critical should rank above low
    assert recs[0]["score"] > recs[1]["score"]


def test_shortage_report():
    donations = []
    requests = [
        {"request_id": "r1", "ngo_name": "NGO A", "item": "Blanket",
         "quantity": 50, "urgency": "critical", "city": "Hyderabad", "status": "open",
         "fulfilled_quantity": 0},
    ]
    allocations = [
        {"request_id": "r1", "quantity": 20},
    ]
    engine = MatchingEngine(FakeRepo(donations), FakeRepo(requests), FakeRepo(allocations))
    report = engine.shortage_report()
    assert len(report) == 1
    assert report[0]["shortage"] == 30