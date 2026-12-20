"""Donation model."""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone


@dataclass
class Donation:
    donation_id: str
    donor_id: str
    donor_name: str
    item: str             # e.g. "Blanket", "Jacket", "Sweater"
    quantity: int
    city: str
    pincode: str
    address: str
    lat: float = 0.0
    lng: float = 0.0
    status: str = "available"   # available | reserved | picked_up | delivered | completed
    image_url: str = ""
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(data):
        return Donation(
            donation_id=data.get("donation_id", ""),
            donor_id=data.get("donor_id", ""),
            donor_name=data.get("donor_name", ""),
            item=data.get("item", ""),
            quantity=int(data.get("quantity", 0)),
            city=data.get("city", ""),
            pincode=data.get("pincode", ""),
            address=data.get("address", ""),
            lat=float(data.get("lat") or 0.0),
            lng=float(data.get("lng") or 0.0),
            status=data.get("status", "available"),
            image_url=data.get("image_url", ""),
            created_at=data.get("created_at", ""),
            updated_at=data.get("updated_at", ""),
        )