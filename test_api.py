import unittest
import tempfile
import os
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from api import app
from database import Database

class TestAPI(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        path = os.path.join(self.temp.name, "test.db")

        self.patcher = patch("api.Database",
                             side_effect=lambda: Database(path))
        self.patcher.start()
        self.client = app.test_client()

    def tearDown(self):
        self.patcher.stop()
        self.temp.cleanup()

    def create_part(self):
        return self.client.post("/parts", json={
            "part_id": 1,
            "name": "Brick",
            "color": "Red",
            "quantity": 100
        })

    def test_crud(self):
        self.assertEqual(self.create_part().status_code, 201)

        response = self.client.get("/parts")
        self.assertEqual(len(response.json), 1)

        response = self.client.patch("/parts/1", json={"amount": -20})
        self.assertEqual(response.json["quantity"], 80)

        response = self.client.delete("/parts/1")
        self.assertEqual(response.status_code, 200)

        self.assertEqual(self.client.get("/parts").json, [])

    def test_concurrency(self):
        self.create_part()

        def adjust(_):
            with app.test_client() as client:
                return client.patch("/parts/1", json={
                    "amount": 1
                }).status_code

        with ThreadPoolExecutor(max_workers=5) as executor:
            results = list(executor.map(adjust, range(10)))

        self.assertEqual(results, [200] * 10)

        response = self.client.get("/parts")
        self.assertEqual(response.json[0]["quantity"], 110)

    def test_undo(self):
        self.create_part()
        self.client.patch("/parts/1", json={"amount": 50})
        self.client.post("/undo")

        response = self.client.get("/parts")
        self.assertEqual(response.json[0]["quantity"], 100)

if __name__ == "__main__":
    unittest.main()