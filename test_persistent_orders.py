import unittest
import tempfile
import os
from database import Database
from inventory import Inventory
from part import Part
from orders import PersistentOrderQueue

class TestPersistentOrders(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.temp.name, "test.db")
        self.db = Database(self.path)

        inventory = Inventory(self.db)
        inventory.add_part(Part(1, "Brick", "Red", 100))

        self.queue = PersistentOrderQueue(self.db)

    def tearDown(self):
        self.db.conn.close()
        self.temp.cleanup()

    def test_persistence_and_fifo(self):
        self.queue.add_order(1, 30)
        self.queue.add_order(1, 20)

        self.db.conn.close()
        self.db = Database(self.path)
        self.queue = PersistentOrderQueue(self.db)

        self.assertEqual(self.queue.process_order(), 1)
        self.assertEqual(Inventory(self.db).parts[1].quantity, 70)

        self.assertEqual(self.queue.process_order(), 2)
        self.assertEqual(Inventory(self.db).parts[1].quantity, 50)

    def test_insufficient_stock(self):
        self.queue.add_order(1, 200)

        with self.assertRaises(ValueError):
            self.queue.process_order()

        self.assertEqual(Inventory(self.db).parts[1].quantity, 100)
        self.assertEqual(self.queue.get_orders()[0][3], "pending")

if __name__ == "__main__":
    unittest.main()