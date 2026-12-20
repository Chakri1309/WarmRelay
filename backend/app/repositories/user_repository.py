"""User repository - DynamoDB backed (local JSON fallback via DynamoDBClient)."""
from typing import List, Optional

from app.models.user import User
from app.repositories.base_repository import BaseRepository


class UserRepository(BaseRepository):
    TABLE = "users"
    ID_FIELD = "user_id"

    def __init__(self, db):
        self.db = db
        self.table = db.table(self.TABLE)

    def _to_item(self, user: User) -> dict:
        return user.to_dict()

    def _from_item(self, item: dict) -> User:
        return User.from_dict(item)

    def create(self, item: dict) -> dict:
        self.table.put_item(Item=item)
        return item

    def get(self, item_id: str) -> Optional[dict]:
        resp = self.table.get_item(Key={self.ID_FIELD: item_id})
        return resp.get("Item")

    def get_by_email(self, email: str) -> Optional[dict]:
        users = self.list()
        for u in users:
            if u.get("email") == email:
                return u
        return None

    def list(self, **filters) -> List[dict]:
        items = self._scan_all()
        if filters:
            result = []
            for item in items:
                if all(item.get(k) == v for k, v in filters.items()):
                    result.append(item)
            return result
        return items

    def _scan_all(self) -> List[dict]:
        # Local path: read entire file
        if hasattr(self.table, "_items"):
            return self.table._items()
        # Real DynamoDB path: scan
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