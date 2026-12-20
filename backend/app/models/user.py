"""User model.

Roles: donor, ngo, volunteer
"""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone


@dataclass
class User:
    user_id: str
    name: str
    email: str
    role: str          # donor | ngo | volunteer
    phone: str = ""
    city: str = ""
    pincode: str = ""
    address: str = ""
    organization: str = ""
    is_verified: bool = False
    created_at: str = ""
    auth_provider: str = "password"  # password | google | google_demo

    def to_dict(self):
        data = asdict(self)
        return data

    @staticmethod
    def from_dict(data):
        return User(
            user_id=data.get("user_id", ""),
            name=data.get("name", ""),
            email=data.get("email", ""),
            role=data.get("role", "donor"),
            phone=data.get("phone", ""),
            city=data.get("city", ""),
            pincode=data.get("pincode", ""),
            address=data.get("address", ""),
            organization=data.get("organization", ""),
            is_verified=data.get("is_verified", False),
            created_at=data.get("created_at", ""),
            auth_provider=data.get("auth_provider", "password"),
        )


def now_iso():
    return datetime.now(timezone.utc).isoformat()