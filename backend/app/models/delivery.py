"""Delivery model - volunteer delivery verification."""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone


@dataclass
class Delivery:
    delivery_id: str
    allocation_id: str
    volunteer_id: str
    volunteer_name: str
    request_id: str
    delivery_code: str          # unique code for verification
    status: str = "assigned"    # assigned | picked_up | delivered | completed
    picked_up_at: str = ""
    delivered_at: str = ""
    created_at: str = ""

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(data):
        return Delivery(
            delivery_id=data.get("delivery_id", ""),
            allocation_id=data.get("allocation_id", ""),
            volunteer_id=data.get("volunteer_id", ""),
            volunteer_name=data.get("volunteer_name", ""),
            request_id=data.get("request_id", ""),
            delivery_code=data.get("delivery_code", ""),
            status=data.get("status", "assigned"),
            picked_up_at=data.get("picked_up_at", ""),
            delivered_at=data.get("delivered_at", ""),
            created_at=data.get("created_at", ""),
        )