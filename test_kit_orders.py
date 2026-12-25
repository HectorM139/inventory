import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from database import Database
from api import app


class TestKitOrders(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "inventory.db"

        self.patcher = patch(
            "api.Database",
            side_effect=lambda: Database(str(self.path))
        )

        self.patcher.start()
        self.client = app.test_client()

        self.client.post("/walker")
        self.client.post("/helicopter")

    def tearDown(self):
        self.patcher.stop()
        self.temp.cleanup()

    def get_part(self, part_id):
        parts = self.client.get("/parts").get_json()

        return next(
            p for p in parts if p["part_id"] == part_id
        )

    def test_reservation(self):
        response = self.client.post("/orders", json={
            "product": "walker",
            "quantity": 1
        })

        self.assertEqual(response.status_code, 201)

        pin = self.get_part(2015)

        self.assertEqual(pin["quantity"], 56)
        self.assertEqual(pin["reserved"], 20)
        self.assertEqual(pin["available"], 36)

    def test_processing(self):
        self.client.post("/orders", json={
            "product": "walker",
            "quantity": 1
        })

        response = self.client.post("/orders/process")

        self.assertEqual(response.status_code, 200)

        pin = self.get_part(2015)

        self.assertEqual(pin["quantity"], 36)
        self.assertEqual(pin["reserved"], 0)

    def test_insufficient_stock(self):
        response = self.client.post("/orders", json={
            "product": "helicopter",
            "quantity": 100
        })

        self.assertEqual(response.status_code, 400)

    def test_cancel_order(self):
        response = self.client.post("/orders", json={
            "product": "walker",
            "quantity": 1
        })

        order_id = response.get_json()["order_id"]

        self.client.post(f"/orders/{order_id}/cancel")

        pin = self.get_part(2015)

        self.assertEqual(pin["quantity"], 56)
        self.assertEqual(pin["reserved"], 0)

    def test_reserved_stock_protection(self):
        self.client.post("/orders", json={
            "product": "walker",
            "quantity": 1
        })

        response = self.client.patch(
            "/parts/2015", json={"amount": -37}
        )

        self.assertEqual(response.status_code, 409)

        response = self.client.delete("/parts/2015")

        self.assertEqual(response.status_code, 409)

    def test_clear_orders(self):
        self.client.post("/orders", json={
            "product": "walker",
            "quantity": 1
        })

        response = self.client.delete(
            "/orders", json={"confirm": "CLEAR"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/orders").get_json(), [])

        pin = self.get_part(2015)

        self.assertEqual(pin["quantity"], 56)
        self.assertEqual(pin["reserved"], 0)


if __name__ == "__main__":
    unittest.main()
    