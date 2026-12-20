"""Amazon SNS client with local console fallback for notifications."""
import json
from datetime import datetime, timezone

# boto3 is only needed for real AWS SNS.
# For local development, we fall back to console logging.
try:
    import boto3  # type: ignore
except ImportError:
    boto3 = None  # type: ignore

from app.config import Config


class SNSClient:
    def __init__(self):
        self.config = Config()
        self.use_sns = self.config.USE_SNS and bool(self.config.SNS_TOPIC_ARN)
        self._sns = None
        if self.use_sns:
            self._sns = boto3.client("sns", region_name=self.config.AWS_REGION)

    def send(self, message, subject="WarmRelay Notification", phone_number=None):
        if self.use_sns and self._sns:
            kwargs = {
                "TopicArn": self.config.SNS_TOPIC_ARN,
                "Message": message,
                "Subject": subject,
            }
            if phone_number:
                kwargs["PhoneNumber"] = phone_number
                kwargs.pop("TopicArn", None)
            try:
                self._sns.publish(**kwargs)
            except Exception as exc:  # pragma: no cover - network
                print(f"[SNS] send failed: {exc}")
        # Always log locally so demo is visible
        print(f"[SNS] {subject}: {message}")

    def notify_delivery_assigned(self, volunteer_name, delivery_code, request_item, request_qty):
        msg = (
            f"New delivery assigned!\n"
            f"Volunteer: {volunteer_name}\n"
            f"Delivery code: {delivery_code}\n"
            f"Item: {request_item} x {request_qty}\n"
            f"Please pick up and deliver to the shelter."
        )
        self.send(msg, subject="WarmRelay - Delivery Assigned")