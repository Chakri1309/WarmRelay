"""Delivery repository - volunteer delivery verification records."""
from typing import List, Optional

from app.models.delivery import Delivery
from app.repositories.base_repository import BaseRepository


class DeliveryRepository(BaseRepository):
    TABLE = "deliveries"
    ID_FIELD = "delivery_id"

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

    def get_by_code(self, delivery_code: str) -> Optional[dict]:
        for item in self._scan_all():
            if item.get("delivery_code") == delivery_code:
                return item
        return None

    def by_volunteer(self, volunteer_id: str) -> List[dict]:
        return [i for i in self._scan_all() if i.get("volunteer_id") == volunteer_id]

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