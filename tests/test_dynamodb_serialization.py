"""Tests for the production DynamoDB value-conversion wrapper.

DynamoDB rejects Python floats and returns numbers as Decimal; these tests
make sure the wrapper converts both ways so boto3 writes succeed and Flask
JSON keeps emitting real numbers instead of numeric strings.
"""
import os
import sys
from decimal import Decimal

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from app.infrastructure.dynamodb import (  # noqa: E402
    DynamoTable,
    _from_dynamo,
    _to_dynamo,
)


class FakeTable:
    """Minimal boto3 Table stand-in that rejects raw Python floats."""

    def __init__(self):
        self.last = {}

    @staticmethod
    def _check_no_floats(value):
        if isinstance(value, float):
            raise TypeError(
                "Float types are not supported. Use Decimal types instead."
            )
        if isinstance(value, dict):
            for item in value.values():
                FakeTable._check_no_floats(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                FakeTable._check_no_floats(item)

    def put_item(self, **kwargs):
        self.last["put"] = kwargs
        self._check_no_floats(kwargs.get("Item"))
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def get_item(self, **kwargs):
        self.last["get"] = kwargs
        return {
            "Item": {
                "quantity": Decimal("50"),
                "lat": Decimal("17.385"),
                "name": "A",
            }
        }

    def scan(self, **kwargs):
        self.last["scan"] = kwargs
        return {"Items": [{"quantity": Decimal("20"), "lng": Decimal("78.4867")}]}

    def update_item(self, **kwargs):
        self.last["update"] = kwargs
        self._check_no_floats(kwargs.get("ExpressionAttributeValues"))
        return {"Attributes": {"quantity": Decimal("20")}}

    def query(self, **kwargs):
        self.last["query"] = kwargs
        return {"Items": [{"user_id": "user_1"}]}

    def delete_item(self, **kwargs):
        return {}

    def transact_write_items(self, **kwargs):
        return {}


def test_to_dynamo_converts_floats_to_decimal_recursively():
    value = _to_dynamo(
        {
            "lat": 17.385,
            "nested": [0.0, {"x": 1.5}],
            "qty": 3,
            "flag": True,
            "none": None,
        }
    )
    assert value["lat"] == Decimal("17.385")
    assert isinstance(value["lat"], Decimal)
    assert isinstance(value["nested"][0], Decimal)
    assert isinstance(value["nested"][1]["x"], Decimal)
    assert value["qty"] == 3
    assert value["flag"] is True
    assert value["none"] is None


def test_from_dynamo_converts_decimals_to_json_numbers():
    value = _from_dynamo(
        {
            "qty": Decimal("20"),
            "lat": Decimal("17.385"),
            "nested": [Decimal("1.0")],
        }
    )
    assert value["qty"] == 20 and isinstance(value["qty"], int)
    assert value["lat"] == 17.385 and isinstance(value["lat"], float)
    assert value["nested"] == [1] and isinstance(value["nested"][0], int)


def test_dynamo_table_wrapper_round_trips_numbers():
    fake = FakeTable()
    table = DynamoTable(fake)

    # Writes must not contain raw floats.
    table.put_item(
        Item={"donation_id": "d1", "quantity": 5, "lat": 17.385, "lng": 78.4867}
    )
    item = fake.last["put"]["Item"]
    assert isinstance(item["lat"], Decimal)
    assert isinstance(item["lng"], Decimal)

    # Reads return plain int/float so Flask JSON emits numbers, not strings.
    got = table.get_item(Key={"donation_id": "d1"})["Item"]
    assert got["quantity"] == 50 and isinstance(got["quantity"], int)
    assert got["lat"] == 17.385 and isinstance(got["lat"], float)

    scanned = table.scan()["Items"][0]
    assert scanned["quantity"] == 20 and isinstance(scanned["quantity"], int)
    assert isinstance(scanned["lng"], float)

    updated = table.update_item(
        Key={"donation_id": "d1"},
        UpdateExpression="SET #q = #q - :qty",
        ExpressionAttributeValues={":qty": 5, ":ratio": 0.5},
    )["Attributes"]
    assert updated["quantity"] == 20 and isinstance(updated["quantity"], int)
    sent_values = fake.last["update"]["ExpressionAttributeValues"]
    assert sent_values[":qty"] == 5 and isinstance(sent_values[":qty"], int)
    assert sent_values[":ratio"] == Decimal("0.5")


def test_wrapper_passes_through_plain_values():
    assert _to_dynamo("abc") == "abc"
    assert _to_dynamo(True) is True
    assert _from_dynamo(True) is True
    assert _from_dynamo("x") == "x"
    assert _from_dynamo(None) is None
