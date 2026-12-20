"""Amazon S3 client with local file fallback for donation images."""
import os
import uuid
from datetime import datetime, timezone

# boto3 / botocore are only needed for real AWS S3.
# For local development, we fall back to local file storage.
try:
    import boto3  # type: ignore
    from botocore.exceptions import ClientError  # type: ignore
except ImportError:
    boto3 = None  # type: ignore
    ClientError = Exception  # type: ignore

from app.config import Config


class S3Client:
    def __init__(self):
        self.config = Config()
        self.use_s3 = self.config.USE_S3 and bool(self.config.S3_BUCKET)
        self._local_dir = os.path.abspath(
            os.path.join(
                os.path.dirname(__file__), "..", "..", "..", "local_data", "uploads"
            )
        )
        self._s3 = None
        if self.use_s3:
            self._s3 = boto3.client(
                "s3",
                region_name=self.config.S3_REGION,
            )

    def _ensure_local_dir(self):
        # Created lazily: on AWS Lambda the deployment package is read-only and
        # S3 is used instead of the local fallback.
        os.makedirs(self._local_dir, exist_ok=True)

    def upload_file(self, file_obj, filename, content_type="image/jpeg"):
        """Upload a file-like object. Returns the public URL/key."""
        if self.use_s3 and self._s3:
            key = f"donations/{uuid.uuid4().hex}/{filename}"
            self._s3.upload_fileobj(
                file_obj,
                self.config.S3_BUCKET,
                key,
                ExtraArgs={"ContentType": content_type},
            )
            return f"s3://{self.config.S3_BUCKET}/{key}"
        # Local fallback
        ext = os.path.splitext(filename)[1]
        key = f"donations/{uuid.uuid4().hex}{ext}"
        self._ensure_local_dir()
        path = os.path.join(self._local_dir, key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        file_obj.seek(0)
        with open(path, "wb") as f:
            f.write(file_obj.read())
        return f"/local_uploads/{key}"

    def delete_file(self, url_or_key):
        if self.use_s3 and self._s3 and url_or_key.startswith("s3://"):
            parts = url_or_key.replace("s3://", "").split("/", 1)
            bucket = parts[0]
            key = parts[1] if len(parts) > 1 else ""
            try:
                self._s3.delete_object(Bucket=bucket, Key=key)
            except ClientError:
                pass
        else:
            # local: best-effort delete
            if url_or_key and url_or_key.startswith("/local_uploads/"):
                rel = url_or_key[len("/local_uploads/"):]
                path = os.path.join(self._local_dir, rel)
                if os.path.exists(path):
                    os.remove(path)