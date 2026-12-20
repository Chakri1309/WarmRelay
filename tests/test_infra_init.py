"""Startup-safety tests for AWS-mode infrastructure clients.

On AWS Lambda the deployment package is read-only, so clients must never try
to create local folders at import / cold-start time when they run against AWS.
"""
import io
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from app.config import Config  # noqa: E402
from app.infrastructure import dynamodb as dynamodb_mod  # noqa: E402
from app.infrastructure import s3 as s3_mod  # noqa: E402
from app.infrastructure.dynamodb import DynamoDBClient  # noqa: E402
from app.infrastructure.s3 import S3Client  # noqa: E402


def _read_only_makedirs(*args, **kwargs):
    raise OSError("Read-only file system (simulated Lambda package)")


def test_dynamodb_aws_mode_never_touches_filesystem_at_startup(monkeypatch):
    monkeypatch.setattr(Config, "USE_LOCAL_STORAGE", False)
    init_calls = []
    monkeypatch.setattr(
        DynamoDBClient, "_init_aws", lambda self: init_calls.append(True)
    )
    monkeypatch.setattr(dynamodb_mod.os, "makedirs", _read_only_makedirs)

    client = DynamoDBClient()

    assert client._use_local is False
    assert init_calls == [True]


def test_s3_aws_mode_never_touches_filesystem_at_startup(monkeypatch):
    class FakeBoto3:
        @staticmethod
        def client(*args, **kwargs):
            return object()

    monkeypatch.setattr(Config, "USE_S3", True)
    monkeypatch.setattr(Config, "S3_BUCKET", "warmrelay-test-images")
    monkeypatch.setattr(s3_mod, "boto3", FakeBoto3)
    monkeypatch.setattr(s3_mod.os, "makedirs", _read_only_makedirs)

    client = S3Client()

    assert client.use_s3 is True


def test_s3_local_upload_creates_its_folder_lazily(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "USE_S3", False)
    monkeypatch.setattr(Config, "S3_BUCKET", "")
    monkeypatch.setattr(s3_mod, "boto3", None)

    client = S3Client()
    target = tmp_path / "uploads"
    client._local_dir = str(target)
    assert not target.exists()  # nothing created at startup

    url = client.upload_file(io.BytesIO(b"fake-jpeg-bytes"), "photo.jpg", "image/jpeg")

    assert url.startswith("/local_uploads/donations/")
    saved = list(target.rglob("*.jpg"))
    assert len(saved) == 1
    assert saved[0].read_bytes() == b"fake-jpeg-bytes"
