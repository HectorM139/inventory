import os
import json
import time
import hmac
import hashlib
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from database import Database
from api import app as admin_app
from shop import app as shop_app
from payments import PRICES


class TestPayments(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp.name) / "inventory.db")

        patches = [
            patch("shop.DB_PATH", self.path),

            patch(
                "api.Database",
                side_effect=lambda: Database(self.path)
            ),

            patch.dict(os.environ, {
                "SHOP_PAYMENT_MODE": "test",
                "STRIPE_SECRET_KEY": "sk_test_mock",
                "STRIPE_WEBHOOK_SECRET": "whsec_mock",
                "SHOP_DEMO_CHECKOUT": "0"
            }),

            patch(
                "payments.stripe.checkout.Session.create",
                return_value=SimpleNamespace(
                    id="cs_test_mock",
                    url="https://checkout.stripe.com/test"
                )
            )
        ]

        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

        self.addCleanup(self.temp.cleanup)

        self.admin = admin_app.test_client()
        self.shop = shop_app.test_client()

        self.admin.post("/walker")
        self.admin.post("/helicopter")

    def create_checkout(self, cart=None):
        if cart is None:
            cart = [
                {"product": "walker", "quantity": 1}
            ]

        return self.shop.post(
            "/api/checkout",
            json={"cart": cart}
        )

    def get_part(self, part_id):
        parts = self.admin.get("/parts").get_json()

        return next(
            part for part in parts
            if part["part_id"] == part_id
        )

    def get_payments(self):
        return self.admin.get("/payments").get_json()

    def webhook(
        self,
        event_type="checkout.session.completed",
        payment_status="paid",
        amount=None,
        invalid_signature=False
    ):

        payment = self.get_payments()[0]

        event = {
            "id": "evt_test_mock",
            "object": "event",
            "type": event_type,
            "livemode": False,
            "data": {
                "object": {
                    "id": "cs_test_mock",
                    "object": "checkout.session",
                    "currency": "usd",
                    "amount_total": (
                        payment["amount"]
                        if amount is None else amount
                    ),
                    "payment_status": payment_status,
                    "metadata": {
                        "payment_id": payment["id"]
                    },
                    "customer_details": {
                        "email": "customer@example.com"
                    },
                    "shipping_details": {
                        "name": "Test Customer",
                        "address": {
                            "country": "US"
                        }
                    }
                }
            }
        }

        payload = json.dumps(event)
        timestamp = int(time.time())

        signature = hmac.new(
            b"whsec_mock",
            f"{timestamp}.{payload}".encode(),
            hashlib.sha256
        ).hexdigest()

        if invalid_signature:
            signature = "invalid"

        return self.shop.post(
            "/api/webhook",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Stripe-Signature": (
                    f"t={timestamp},v1={signature}"
                )
            }
        )

    def test_checkout_reserves_stock(self):

        response = self.create_checkout()

        self.assertEqual(response.status_code, 201)

        pin = self.get_part(2015)

        self.assertEqual(pin["quantity"], 56)
        self.assertEqual(pin["reserved"], 20)
        self.assertEqual(pin["available"], 36)

    def test_unpaid_order_cannot_process(self):

        self.create_checkout()

        response = self.admin.post("/orders/process")

        self.assertEqual(response.status_code, 400)

        self.assertEqual(
            self.get_part(2015)["quantity"], 56
        )

    def test_paid_order_can_process(self):

        self.create_checkout()

        response = self.webhook()

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            self.get_payments()[0]["status"], "paid"
        )

        response = self.admin.post("/orders/process")

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            self.get_part(2015)["quantity"], 36
        )

    def test_duplicate_webhook(self):

        self.create_checkout()

        self.assertEqual(self.webhook().status_code, 200)
        self.assertEqual(self.webhook().status_code, 200)

        orders = self.admin.get("/orders").get_json()

        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0]["status"], "pending")

    def test_expired_checkout(self):

        self.create_checkout()

        response = self.webhook(
            event_type="checkout.session.expired",
            payment_status="unpaid"
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            self.get_part(2015)["available"], 56
        )

        self.assertEqual(
            self.get_payments()[0]["status"], "cancelled"
        )

    def test_invalid_signature(self):

        self.create_checkout()

        response = self.webhook(invalid_signature=True)

        self.assertEqual(response.status_code, 400)

        self.assertEqual(
            self.get_payments()[0]["status"],
            "awaiting_payment"
        )

    def test_incorrect_amount(self):

        self.create_checkout()

        response = self.webhook(
            amount=PRICES["walker"] - 1
        )

        self.assertEqual(response.status_code, 400)

        self.assertEqual(
            self.get_payments()[0]["status"],
            "awaiting_payment"
        )

    def test_shared_inventory_overselling(self):

        self.admin.patch(
            "/parts/2015",
            json={"amount": -1}
        )

        response = self.create_checkout([
            {"product": "walker", "quantity": 1},
            {"product": "helicopter", "quantity": 1}
        ])

        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.get_payments(), [])

    def test_payment_order_protection(self):

        self.create_checkout()

        self.admin.delete(
            "/orders",
            json={"confirm": "CLEAR"}
        )

        orders = self.admin.get("/orders").get_json()

        self.assertEqual(len(orders), 1)

        response = self.admin.delete("/parts/2015")

        self.assertEqual(response.status_code, 409)

    def test_checkout_disabled(self):

        with patch.dict(os.environ, {
            "SHOP_PAYMENT_MODE": "",
            "SHOP_DEMO_CHECKOUT": "0"
        }):

            response = self.create_checkout()

            self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
    