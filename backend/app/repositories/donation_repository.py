"""Donation repository."""
from typing import List, Optional

from app.models.donation import Donation
from app.repositories.base_repository import BaseRepository
from app.infrastructure.dynamodb import _dynamo_error_code


class DonationRepository(BaseRepository):
    TABLE = "donations"
    ID_FIELD = "donation_id"

    def __init__(self, db):
        self.db = db
        self.table = db.table(self.TABLE)

    def create(self, item: dict) -> dict:
        self.table.put_item(Item=item)
        return item

    def get(self, item_id: str) -> Optional[dict]:
        resp = self.table.get_item(Key={self.ID_FIELD: item_id})
        return resp.get("Item")

    def list(self, **filters) -> List[dict]:
        items = self._scan_all()
        if filters:
            return [i for i in items if all(i.get(k) == v for k, v in filters.items())]
        return items

    def _scan_all(self) -> List[dict]:
        if hasattr(self.table, "_items"):
            return self.table._items()
        items = []
        resp = self.table.scan()
        items.extend(resp.get("Items", []))
        while resp.get("LastEvaluatedKey"):
            resp = self.table.scan(ExclusiveStartKey=resp["LastEvaluatedKey"])
            items.extend(resp.get("Items", []))
        return items

    def get_available(self, item_type: str = None, city: str = None) -> List[dict]:
        items = self._scan_all()
        result = [
            i for i in items
            if i.get("status") == "available"
        ]
        if item_type:
            result = [i for i in result if i.get("item", "").lower() == item_type.lower()]
        if city:
            result = [i for i in result if i.get("city", "").lower() == city.lower()]
        return result

    def reserve(self, donation_id: str, quantity: int) -> bool:
        """Atomically reserve a donation using conditional update.

        Returns True if reservation succeeded, False if donation unavailable
        or insufficient quantity.
        """
        item = self.get(donation_id)
        if not item:
            return False
        if item.get("status") != "available":
            return False
        if int(item.get("quantity", 0)) < quantity:
            return False
        # Conditional update: only succeeds while the donation is still
        # available and has enough quantity. On DynamoDB this is a single
        # atomic write, so two concurrent claims can never both succeed.
        try:
            self.table.update_item(
                Key={self.ID_FIELD: donation_id},
                UpdateExpression="SET #s = :reserved, #q = #q - :qty, #u = :now",
                ConditionExpression="#s = :available AND #q >= :qty",
                ExpressionAttributeNames={"#s": "status", "#q": "quantity", "#u": "updated_at"},
                ExpressionAttributeValues={
                    ":available": "available",
                    ":reserved": "reserved",
                    ":qty": quantity,
                    ":now": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
                },
                ReturnValues="UPDATED_NEW",
            )
            return True
        except Exception as exc:
            if _dynamo_error_code(exc) == "ConditionalCheckFailedException":
                return False
            raise

    def update(self, item_id: str, changes: dict) -> Optional[dict]:
        item = self.get(item_id)
        if not item:
            return None
        item.update(changes)
        self.table.put_item(Item=item)
        return item

    def delete(self, item_id: str) -> bool:
        item = self.get(item_id)
        if not item:
            return False
        self.table.delete_item(Key={self.ID_FIELD: item_id})
        return True