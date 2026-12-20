"""Allocation service - orchestrates donation-to-request matching with
atomic reservation and duplicate-claim prevention."""
import uuid
from datetime import datetime, timezone

from app.models.allocation import Allocation
from app.models.delivery import Delivery
from app.models.request import Request


def _now():
    return datetime.now(timezone.utc).isoformat()


class AllocationService:
    def __init__(self, allocation_repo, donation_repo, request_repo, delivery_repo):
        self.allocation_repo = allocation_repo
        self.donation_repo = donation_repo
        self.request_repo = request_repo
        self.delivery_repo = delivery_repo

    def create_allocation(self, donation_id: str, request_id: str,
                          quantity: int, volunteer_id: str = "",
                          volunteer_name: str = "") -> dict:
        """Allocate a donation to a request.

        Uses conditional update to prevent double-reservation of the same
        donation (duplicate-claim prevention).
        """
        donation = self.donation_repo.get(donation_id)
        if not donation:
            return {"ok": False, "error": "Donation not found"}
        if donation.get("status") != "available":
            return {"ok": False, "error": "Donation is not available"}
        if int(donation.get("quantity", 0)) < quantity:
            return {"ok": False, "error": "Insufficient quantity"}

        request = self.request_repo.get(request_id)
        if not request:
            return {"ok": False, "error": "Request not found"}
        if request.get("status") not in ("open", "partially_fulfilled"):
            return {"ok": False, "error": "Request is not open"}
        request_remaining = max(
            0,
            int(request.get("quantity", 0) or 0)
            - int(request.get("fulfilled_quantity", 0) or 0),
        )
        if quantity > request_remaining:
            return {
                "ok": False,
                "error": f"Quantity exceeds what this request still needs ({request_remaining})",
            }

        # Atomic reservation: mark donation reserved and reduce quantity
        try:
            reserved_ok = self.donation_repo.reserve(donation_id, quantity)
        except TypeError:
            reserved_ok = False
        if not reserved_ok:
            # Fallback for non-atomic backends: re-check before updating.
            donation = self.donation_repo.get(donation_id)
            if not donation or donation.get("status") != "available":
                return {"ok": False, "error": "Donation was claimed by another volunteer"}
            if int(donation.get("quantity", 0)) < quantity:
                return {"ok": False, "error": "Insufficient quantity"}
            donation["status"] = "reserved"
            donation["quantity"] = int(donation.get("quantity", 0)) - quantity
            donation["updated_at"] = _now()
            self.donation_repo.update(donation_id, donation)
            reserved_ok = True

        allocation = Allocation(
            allocation_id=f"alloc_{uuid.uuid4().hex[:12]}",
            donation_id=donation_id,
            request_id=request_id,
            quantity=quantity,
            status="allocated",
            volunteer_id=volunteer_id,
            created_at=_now(),
        )
        self.allocation_repo.create(allocation.to_dict())

        # Update request fulfilled quantity
        self.request_repo.update_fulfilled(request_id, quantity)

        # Create a delivery record so a volunteer can pick it up
        delivery_code = f"WR{uuid.uuid4().hex[:8].upper()}"
        delivery = Delivery(
            delivery_id=f"del_{uuid.uuid4().hex[:12]}",
            allocation_id=allocation.allocation_id,
            volunteer_id=volunteer_id,
            volunteer_name=volunteer_name,
            request_id=request_id,
            delivery_code=delivery_code,
            status="assigned" if volunteer_id else "pending_volunteer",
            created_at=_now(),
        )
        self.delivery_repo.create(delivery.to_dict())

        return {
            "ok": True,
            "allocation": allocation.to_dict(),
            "delivery": delivery.to_dict(),
            "delivery_code": delivery_code,
        }

    def claim_delivery(self, delivery_id: str, volunteer_id: str,
                       volunteer_name: str) -> dict:
        """Volunteer claims a delivery. Prevents duplicate claims."""
        delivery = self.delivery_repo.get(delivery_id)
        if not delivery:
            return {"ok": False, "error": "Delivery not found"}
        if delivery.get("status") != "assigned" and delivery.get("status") != "pending_volunteer":
            return {"ok": False, "error": "Delivery already claimed or completed"}
        if delivery.get("volunteer_id") and delivery.get("volunteer_id") != volunteer_id:
            return {"ok": False, "error": "Delivery already assigned to another volunteer"}

        delivery["volunteer_id"] = volunteer_id
        delivery["volunteer_name"] = volunteer_name
        delivery["status"] = "assigned"
        self.delivery_repo.update(delivery_id, delivery)
        return {"ok": True, "delivery": delivery}

    def mark_picked_up(self, delivery_id: str) -> dict:
        delivery = self.delivery_repo.get(delivery_id)
        if not delivery:
            return {"ok": False, "error": "Delivery not found"}
        delivery["status"] = "picked_up"
        delivery["picked_up_at"] = _now()
        self.delivery_repo.update(delivery_id, delivery)
        alloc = self.allocation_repo.get(delivery.get("allocation_id"))
        if alloc:
            alloc["status"] = "picked_up"
            self.allocation_repo.update(delivery.get("allocation_id"), alloc)
        if alloc:
            self.donation_repo.update(alloc.get("donation_id"), {"status": "picked_up", "updated_at": _now()})
        return {"ok": True, "delivery": delivery}

    def mark_delivered(self, delivery_id: str, delivery_code: str) -> dict:
        """Confirm delivery using the unique delivery code."""
        delivery = self.delivery_repo.get_by_code(delivery_code)
        if not delivery:
            return {"ok": False, "error": "Invalid delivery code"}
        if str(delivery.get("delivery_id")) != str(delivery_id):
            return {"ok": False, "error": "Delivery code does not match this delivery"}
        if delivery.get("status") in ("delivered", "completed"):
            return {"ok": False, "error": "Delivery already confirmed"}

        delivery["status"] = "delivered"
        delivery["delivered_at"] = _now()
        self.delivery_repo.update(delivery_id, delivery)

        alloc = self.allocation_repo.get(delivery.get("allocation_id"))
        if alloc:
            alloc["status"] = "delivered"
            self.allocation_repo.update(delivery.get("allocation_id"), alloc)
            # Mark donation delivered
            self.donation_repo.update(alloc.get("donation_id"), {"status": "delivered", "updated_at": _now()})
            # Check if request fully fulfilled
            req = self.request_repo.get(alloc.get("request_id"))
            if req:
                # Recalculate fulfilled
                all_allocs = self.allocation_repo.by_request(alloc.get("request_id"))
                total = sum(int(a.get("quantity", 0)) for a in all_allocs if a.get("status") == "delivered")
                self.request_repo.update(alloc.get("request_id"), {
                    "fulfilled_quantity": total,
                    "status": "fulfilled" if total >= int(req.get("quantity", 0)) else "partially_fulfilled",
                    "updated_at": _now(),
                })
        return {"ok": True, "delivery": delivery}

    def get_stats(self) -> dict:
        donations = self.donation_repo.list()
        requests = self.request_repo.list()
        allocations = self.allocation_repo.list()
        deliveries = self.delivery_repo.list()

        total_donated = sum(int(d.get("quantity", 0)) for d in donations)
        total_delivered = sum(int(d.get("quantity", 0)) for d in donations if d.get("status") == "delivered")
        total_requests = len(requests)
        fulfilled_requests = sum(1 for r in requests if r.get("status") == "fulfilled")
        pending_deliveries = sum(1 for d in deliveries if d.get("status") in ("assigned", "picked_up"))
        urgent_requests = sum(1 for r in requests if r.get("urgency") == "critical" and r.get("status") in ("open", "partially_fulfilled"))

        return {
            "total_donated": total_donated,
            "total_delivered": total_delivered,
            "total_requests": total_requests,
            "fulfilled_requests": fulfilled_requests,
            "pending_deliveries": pending_deliveries,
            "urgent_requests": urgent_requests,
            "donations_count": len(donations),
            "requests_count": total_requests,
        }