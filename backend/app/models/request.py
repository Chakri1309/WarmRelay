"""NGO supply request model."""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone


@dataclass
class Request:
    request_id: str
    ngo_id: str
    ngo_name: str
    item: str
    quantity: int
    urgency: str = "medium"     # low | medium | high | critical
    city: str = ""
    pincode: str = ""
    address: str = ""
    lat: float = 0.0
    lng: float = 0.0
    status: str = "open"        # open | partially_fulfilled | fulfilled | closed
    fulfilled_quantity: int = 0
    created_at: str = ""
    updated_at: str = ""

    @property
    def remaining(self):
        return max(0, self.quantity - self.fulfilled_quantity)

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(data):
        return Request(
            request_id=data.get("request_id", ""),
            ngo_id=data.get("ngo_id", ""),
            ngo_name=data.get("ngo_name", ""),
            item=data.get("item", ""),
            quantity=int(data.get("quantity", 0)),
            urgency=data.get("urgency", "medium"),
            city=data.get("city", ""),
            pincode=data.get("pincode", ""),
            address=data.get("address", ""),
            lat=float(data.get("lat") or 0.0),
            lng=float(data.get("lng") or 0.0),
            status=data.get("status", "open"),
            fulfilled_quantity=int(data.get("fulfilled_quantity", 0)),
            created_at=data.get("created_at", ""),
            updated_at=data.get("updated_at", ""),
        )