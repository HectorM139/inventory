import unittest
import subprocess
import sys

class TestSecurity(unittest.TestCase):
    def test_authentication(self):
        code = """
import os
from werkzeug.security import generate_password_hash

os.environ["INVENTORY_ADMIN"] = "testuser"
os.environ["INVENTORY_PASSWORD_HASH"] = generate_password_hash("testpass")
os.environ["INVENTORY_ORIGIN"] = "http://localhost:5002"

from secure import app

client = app.test_client()

assert client.get("/").status_code == 401

assert client.get("/", auth=("testuser", "wrong")).status_code == 401

assert client.get("/", auth=("testuser", "testpass")).status_code == 200

assert client.post(
    "/undo",
    auth=("testuser", "testpass"),
    headers={"Origin": "https://other.example"}
).status_code == 403
"""

        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True
        )

        self.assertEqual(result.returncode, 0, result.stderr)

if __name__ == "__main__":
    unittest.main()