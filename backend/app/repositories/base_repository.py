"""Base repository defining the interface all repositories implement.

This keeps business logic independent of DynamoDB vs SQLite vs local JSON.
"""
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional


class BaseRepository(ABC):
    @abstractmethod
    def create(self, item: dict) -> dict:
        ...

    @abstractmethod
    def get(self, item_id: str) -> Optional[dict]:
        ...

    @abstractmethod
    def list(self, **filters) -> List[dict]:
        ...

    @abstractmethod
    def update(self, item_id: str, changes: dict) -> Optional[dict]:
        ...

    @abstractmethod
    def delete(self, item_id: str) -> bool:
        ...