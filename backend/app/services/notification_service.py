"""Notification service - wraps SNS with local console fallback."""
from app.models.user import User


class NotificationService:
    def __init__(self, sns_client):
        self.sns = sns_client

    def notify_new_request(self, ngo_name: str, item: str, quantity: int,
                           urgency: str, city: str):
        msg = (
            f"New supply request received!\n"
            f"NGO: {ngo_name}\n"
            f"Item: {item} x {quantity}\n"
            f"Urgency: {urgency}\n"
            f"City: {city}\n"
            f"WarmRelay matching engine is evaluating available donations."
        )
        self.sns.send(msg, subject="WarmRelay - New Request")

    def notify_delivery_assigned(self, volunteer_name: str, delivery_code: str,
                                 item: str, quantity: int):
        self.sns.notify_delivery_assigned(volunteer_name, delivery_code, item, quantity)

    def notify_delivery_confirmed(self, donor_name: str, item: str,
                                  quantity: int, ngo_name: str):
        msg = (
            f"Delivery confirmed! Thank you.\n"
            f"Donor: {donor_name}\n"
            f"Item: {item} x {quantity}\n"
            f"Delivered to: {ngo_name}\n"
            f"Your donation has reached those in need."
        )
        self.sns.send(msg, subject="WarmRelay - Delivery Confirmed")