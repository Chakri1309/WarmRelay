"""DynamoDB infrastructure client with local development fallback.

When USE_LOCAL_STORAGE is true, data is persisted to JSON files under
local_data/ at the repository root so you can develop and test without an
AWS account. The folder lives outside backend/ so it can never be packaged
into the AWS Lambda deployment artifact.
When false, it talks to real DynamoDB (DynamoDB Local or AWS).
"""
import json
import os
import threading
from datetime import datetime, timezone
from decimal import Decimal

from app.config import Config

# boto3 / botocore are only needed for real AWS DynamoDB.
# For local development (USE_LOCAL_STORAGE=true), we fall back to JSON files.
try:
    import boto3  # type: ignore
    from botocore.exceptions import ClientError  # type: ignore
except ImportError:
    boto3 = None  # type: ignore
    ClientError = Exception  # type: ignore


# ---------------------------------------------------------------------------
# DynamoDB value conversion
# ---------------------------------------------------------------------------
# boto3 rejects Python floats (DynamoDB has no float type) and returns numbers
# as Decimal. Convert at the storage boundary so repositories and Flask JSON
# only ever see plain int / float values.
def _to_dynamo(value):
    """Convert a Python value into a boto3-safe DynamoDB value."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, (int, str, Decimal, bytes)):
        return value
    if isinstance(value, dict):
        return {k: _to_dynamo(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_dynamo(v) for v in value]
    return value


def _from_dynamo(value):
    """Convert Decimal values returned by DynamoDB back into int / float."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, Decimal):
        try:
            if value == value.to_integral_value():
                return int(value)
        except Exception:
            pass
        return float(value)
    if isinstance(value, dict):
        return {k: _from_dynamo(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_from_dynamo(v) for v in value]
    return value


def _dynamo_error_code(exc):
    """Extract the AWS error code from a botocore ClientError (best effort)."""
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        code = (response.get("Error") or {}).get("Code")
        if code:
            return str(code)
    args = getattr(exc, "args", None) or ()
    if args and isinstance(args[0], dict):
        return str((args[0].get("Error") or {}).get("Code") or "")
    return ""


class DynamoTable:
    """Thin wrapper around a boto3 DynamoDB Table.

    Handles float <-> Decimal conversion on every read and write so the rest
    of the app stays plain-Python and JSON-friendly.
    """

    def __init__(self, table):
        self._table = table

    def put_item(self, **kwargs):
        if "Item" in kwargs:
            kwargs["Item"] = _to_dynamo(kwargs["Item"])
        if "ExpressionAttributeValues" in kwargs:
            kwargs["ExpressionAttributeValues"] = _to_dynamo(
                kwargs["ExpressionAttributeValues"]
            )
        return self._table.put_item(**kwargs)

    def get_item(self, **kwargs):
        if "Key" in kwargs:
            kwargs["Key"] = _to_dynamo(kwargs["Key"])
        resp = self._table.get_item(**kwargs)
        if isinstance(resp, dict) and "Item" in resp:
            resp["Item"] = _from_dynamo(resp["Item"])
        return resp

    def update_item(self, **kwargs):
        if "Key" in kwargs:
            kwargs["Key"] = _to_dynamo(kwargs["Key"])
        if "ExpressionAttributeValues" in kwargs:
            kwargs["ExpressionAttributeValues"] = _to_dynamo(
                kwargs["ExpressionAttributeValues"]
            )
        resp = self._table.update_item(**kwargs)
        if isinstance(resp, dict) and "Attributes" in resp:
            resp["Attributes"] = _from_dynamo(resp["Attributes"])
        return resp

    def delete_item(self, **kwargs):
        if "Key" in kwargs:
            kwargs["Key"] = _to_dynamo(kwargs["Key"])
        return self._table.delete_item(**kwargs)

    def scan(self, **kwargs):
        if "ExpressionAttributeValues" in kwargs:
            kwargs["ExpressionAttributeValues"] = _to_dynamo(
                kwargs["ExpressionAttributeValues"]
            )
        resp = self._table.scan(**kwargs)
        if isinstance(resp, dict) and "Items" in resp:
            resp["Items"] = _from_dynamo(resp["Items"])
        return resp

    def query(self, **kwargs):
        if "ExpressionAttributeValues" in kwargs:
            kwargs["ExpressionAttributeValues"] = _to_dynamo(
                kwargs["ExpressionAttributeValues"]
            )
        resp = self._table.query(**kwargs)
        if isinstance(resp, dict) and "Items" in resp:
            resp["Items"] = _from_dynamo(resp["Items"])
        return resp

    def transact_write_items(self, **kwargs):
        if "TransactItems" in kwargs:
            kwargs["TransactItems"] = _to_dynamo(kwargs["TransactItems"])
        return self._table.transact_write_items(**kwargs)


class DynamoDBClient:
    """Wrapper around DynamoDB (real or file-backed) with the same table API."""

    def __init__(self):
        self.config = Config()
        self._use_local = self.config.USE_LOCAL_STORAGE
        self._local_dir = os.path.join(
            os.path.dirname(__file__), "..", "..", "..", "local_data"
        )
        self._local_dir = os.path.abspath(self._local_dir)
        # Optional override (used by tests so they never touch real local data)
        override_dir = os.getenv("LOCAL_DATA_DIR")
        if override_dir:
            self._local_dir = os.path.abspath(override_dir)
        self._locks = {}
        self._dynamodb = None
        self._tables = {}

        if self._use_local:
            # Only the local JSON fallback needs a writable folder. On AWS
            # Lambda the deployment package is read-only, so never create it
            # when DynamoDB is used.
            try:
                os.makedirs(self._local_dir, exist_ok=True)
            except OSError:
                # Read-only filesystem: directory is created lazily on write.
                pass
        else:
            self._init_aws()

    # ------------------------------------------------------------------
    # AWS initialisation
    # ------------------------------------------------------------------
    def _init_aws(self):
        import boto3
        from botocore.exceptions import ClientError
        kwargs = {"region_name": self.config.AWS_REGION}
        if self.config.DYNAMODB_ENDPOINT_URL:
            kwargs["endpoint_url"] = self.config.DYNAMODB_ENDPOINT_URL
        self._dynamodb = boto3.resource("dynamodb", **kwargs)
        self._client = boto3.client("dynamodb", **kwargs)

    # ------------------------------------------------------------------
    # Table access (real DynamoDB or JSON file)
    # ------------------------------------------------------------------
    def _table_name(self, logical_name):
        mapping = {
            "users": self.config.table_users,
            "donations": self.config.table_donations,
            "requests": self.config.table_requests,
            "allocations": self.config.table_allocations,
            "deliveries": self.config.table_deliveries,
            "notifications": self.config.table_notifications,
        }
        return mapping.get(logical_name, logical_name)

    def table(self, logical_name):
        """Return a table-like object for the given logical table name."""
        if self._use_local:
            return LocalTable(self, logical_name)
        real_name = self._table_name(logical_name)
        if real_name not in self._tables:
            self._tables[real_name] = DynamoTable(self._dynamodb.Table(real_name))
        return self._tables[real_name]

    # ------------------------------------------------------------------
    # Local (JSON file) storage helpers
    # ------------------------------------------------------------------
    def _local_path(self, logical_name):
        return os.path.join(self._local_dir, f"{logical_name}.json")

    def _local_lock(self, logical_name):
        if logical_name not in self._locks:
            self._locks[logical_name] = threading.Lock()
        return self._locks[logical_name]

    def _local_read(self, logical_name):
        path = self._local_path(logical_name)
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as f:
            try:
                return json.load(f)
            except json.JSONDecodeError:
                return []

    def _local_write(self, logical_name, items):
        path = self._local_path(logical_name)
        os.makedirs(self._local_dir, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=2, default=str)

    def ensure_tables(self):
        """Create tables if they don't exist (real DynamoDB only).

        For local storage, files are created on first write.
        """
        if self._use_local:
            return

        existing = {t.name for t in self._dynamodb.tables.all()}
        tables = [
            (self.config.table_users, "user_id"),
            (self.config.table_donations, "donation_id"),
            (self.config.table_requests, "request_id"),
            (self.config.table_allocations, "allocation_id"),
            (self.config.table_deliveries, "delivery_id"),
            (self.config.table_notifications, "notification_id"),
        ]
        for table_name, key in tables:
            if table_name in existing:
                continue
            self._dynamodb.create_table(
                TableName=table_name,
                KeySchema=[{"AttributeName": key, "KeyType": "HASH"}],
                AttributeDefinitions=[{"AttributeName": key, "AttributeType": "S"}],
                BillingMode="PAY_PER_REQUEST",
            )
            print(f"[WarmRelay] Created DynamoDB table: {table_name}")


class LocalTable:
    """File-backed table mimicking DynamoDB Table methods used by repositories."""

    def __init__(self, client, logical_name):
        self.client = client
        self.logical_name = logical_name

    def _items(self):
        with self.client._local_lock(self.logical_name):
            return list(self.client._local_read(self.logical_name))

    def _save(self, items):
        with self.client._local_lock(self.logical_name):
            self.client._local_write(self.logical_name, items)

    def put_item(self, Item):
        items = self._items()
        items = [i for i in items if i.get(self._key()) != Item.get(self._key())]
        items.append(Item)
        self._save(items)
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def get_item(self, Key):
        items = self._items()
        key_name = list(Key.keys())[0]
        key_value = Key[key_name]
        for item in items:
            if item.get(key_name) == key_value:
                return {"Item": item}
        return {}

    def query(self, KeyConditionExpression=None, FilterExpression=None,
              ExpressionAttributeNames=None, ExpressionAttributeValues=None,
              IndexName=None, Limit=None):
        """Very small subset of DynamoDB query used by our repositories.

        Supports equality on the partition key only (Key = :val).
        """
        items = self._items()
        # Parse simple "pk = :v1" condition
        key_name = None
        key_value = None
        if ExpressionAttributeNames and ExpressionAttributeValues:
            # Find the attribute name used in the key condition
            import re
            m = re.search(r"#(\w+)\s*=\s*:(\w+)", KeyConditionExpression or "")
            if m:
                attr_alias, val_alias = m.group(1), m.group(2)
                key_name = ExpressionAttributeNames.get(f"#{attr_alias}", attr_alias)
                key_value = ExpressionAttributeValues.get(f":{val_alias}")
        results = []
        for item in items:
            if key_name and item.get(key_name) == key_value:
                results.append(item)
        return {"Items": results, "Count": len(results)}

    def update_item(self, Key, UpdateExpression, ExpressionAttributeNames,
                    ExpressionAttributeValues, ConditionExpression=None,
                    ReturnValues="UPDATED_NEW"):
        items = self._items()
        key_name = list(Key.keys())[0]
        key_value = Key[key_name]
        target = None
        target_index = None
        for i, item in enumerate(items):
            if item.get(key_name) == key_value:
                target = item
                target_index = i
                break
        if target is None:
            raise ClientError(
                {"Error": {"Code": "ConditionalCheckFailedException",
                           "Message": "Item not found"}},
                "UpdateItem",
            )
        # Condition check
        if ConditionExpression:
            if not self._eval_condition(target, ConditionExpression,
                                        ExpressionAttributeNames,
                                        ExpressionAttributeValues):
                raise ClientError(
                    {"Error": {"Code": "ConditionalCheckFailedException",
                               "Message": "Conditional request failed"}},
                    "UpdateItem",
                )
        # Apply update (supports SET and REMOVE only)
        self._apply_update(target, UpdateExpression, ExpressionAttributeNames,
                           ExpressionAttributeValues)
        items[target_index] = target
        self._save(items)
        return {
            "Attributes": target,
            "ResponseMetadata": {"HTTPStatusCode": 200},
        }

    def delete_item(self, Key):
        items = self._items()
        key_name = list(Key.keys())[0]
        key_value = Key[key_name]
        items = [i for i in items if i.get(key_name) != key_value]
        self._save(items)
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def transact_write_items(self, TransactItems):
        """Minimal local transaction support: executes Put/Update in order.

        Rollback is not implemented for local JSON storage; the production
        DynamoDB path uses real atomic transactions.
        """
        results = []
        for action in TransactItems:
            if "Put" in action:
                self.put_item(action["Put"]["Item"])
                results.append({})
            elif "Update" in action:
                upd = action["Update"]
                self.update_item(
                    upd["Key"], upd["UpdateExpression"],
                    upd.get("ExpressionAttributeNames", {}),
                    upd.get("ExpressionAttributeValues", {}),
                    upd.get("ConditionExpression"),
                    upd.get("ReturnValues", "UPDATED_NEW"),
                )
                results.append({})
        return {"Responses": results}

    def _key(self):
        return f"{self.logical_name.rstrip('s')}_id"

    # ---- condition / update expression helpers (tiny subset) ----
    def _eval_condition(self, item, condition, names, values):
        """Evaluate a small subset of DynamoDB ConditionExpressions.

        Supports clauses joined by AND: attribute_not_exists(#a),
        attribute_exists(#a), and #a <op> :v where op is =, <>, <, <=, >, >=.
        """
        import re

        names = names or {}
        values = values or {}
        clauses = re.split(r"\s+AND\s+", condition or "", flags=re.IGNORECASE)
        for clause in clauses:
            clause = clause.strip()
            if not clause:
                continue
            m = re.match(r"attribute_not_exists\(#(\w+)\)", clause)
            if m:
                attr = names.get(f"#{m.group(1)}", m.group(1))
                if item.get(attr) not in (None, ""):
                    return False
                continue
            m = re.match(r"attribute_exists\(#(\w+)\)", clause)
            if m:
                attr = names.get(f"#{m.group(1)}", m.group(1))
                if item.get(attr) in (None, ""):
                    return False
                continue
            m = re.match(r"#(\w+)\s*(<=|>=|<>|=|<|>)\s*:(\w+)$", clause)
            if m:
                attr = names.get(f"#{m.group(1)}", m.group(1))
                op = m.group(2)
                expected = values.get(f":{m.group(3)}")
                actual = item.get(attr)
                if actual is None:
                    return False
                try:
                    if op == "=" and actual != expected:
                        return False
                    if op == "<>" and actual == expected:
                        return False
                    if op == "<" and not actual < expected:
                        return False
                    if op == "<=" and not actual <= expected:
                        return False
                    if op == ">" and not actual > expected:
                        return False
                    if op == ">=" and not actual >= expected:
                        return False
                except TypeError:
                    return False
                continue
            # Unknown clause: stay lenient (previous behaviour).
        return True

    def _apply_update(self, item, update_expr, names, values):
        import re
        # Supports SET #a = :v, #a = #a + :v, #a = #a - :v, REMOVE #a
        set_part = re.search(r"SET(.*)(?=REMOVE|$)", update_expr, re.IGNORECASE)
        remove_part = re.search(r"REMOVE(.*)", update_expr, re.IGNORECASE)

        if set_part:
            for chunk in set_part.group(1).split(","):
                chunk = chunk.strip()
                m = re.match(
                    r"#(\w+)\s*=\s*(#(\w+)\s*([+-])\s*:(\w+)|:(\w+))", chunk
                )
                if not m:
                    continue
                target_attr = names.get(f"#{m.group(1)}", m.group(1))
                if m.group(3):  # increment / decrement: #a = #a +/- :v
                    src_attr = names.get(f"#{m.group(3)}", m.group(3))
                    delta = int(values.get(f":{m.group(5)}", 0))
                    if m.group(4) == "-":
                        delta = -delta
                    item[target_attr] = int(item.get(src_attr, 0)) + delta
                else:  # set: #a = :v
                    val_key = m.group(6)
                    item[target_attr] = values.get(f":{val_key}")

        if remove_part:
            for chunk in remove_part.group(1).split(","):
                chunk = chunk.strip()
                m = re.match(r"#(\w+)", chunk)
                if m:
                    attr = names.get(f"#{m.group(1)}", m.group(1))
                    item.pop(attr, None)