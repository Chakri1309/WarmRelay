"""NGO request repository."""
from typing import List, Optional

from app.models.request import Request
from app.repositories.base_repository import BaseRepository


class RequestRepository(BaseRepository):
    TABLE = "requests"
    ID_FIELD = "request_id"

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

    def get_open(self) -> List[dict]:
        return [i for i in self._scan_all() if i.get("status") in ("open", "partially_fulfilled")]

    def update_fulfilled(self, request_id: str, added_qty: int) -> Optional[dict]:
        item = self.get(request_id)
        if not item:
            return None
        new_fulfilled = int(item.get("fulfilled_quantity", 0)) + added_qty
        item["fulfilled_quantity"] = new_fulfilled
        if new_fulfilled >= int(item.get("quantity", 0)):
            item["status"] = "fulfilled"
        else:
            item["status"] = "partially_fulfilled"
        self.table.put_item(Item=item)
        return item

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