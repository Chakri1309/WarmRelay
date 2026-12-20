"""Allocation model - matches a donation to a request."""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone


@dataclass
class Allocation:
    allocation_id: str
    donation_id: str
    request_id: str
    quantity: int
    status: str = "allocated"   # allocated | picked_up | delivered
    volunteer_id: str = ""
    created_at: str = ""

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(data):
        return Allocation(
            allocation_id=data.get("allocation_id", ""),
            donation_id=data.get("donation_id", ""),
            request_id=data.get("request_id", ""),
            quantity=int(data.get("quantity", 0)),
            status=data.get("status", "allocated"),
            volunteer_id=data.get("volunteer_id", ""),
            created_at=data.get("created_at", ""),
        )