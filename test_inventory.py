import unittest
from part import Part
from inventory import Inventory
from database import Database
from orders import OrderQueue

class TestInventory(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.inventory = Inventory(self.db)

    def tearDown(self):
        self.db.conn.close()

    def test_add_part(self):
        self.inventory.add_part(Part(1, "Brick", "Red", 100))
        self.assertEqual(self.inventory.parts[1].quantity, 100)

    def test_duplicate(self):
        self.inventory.add_part(Part(1, "Brick", "Red", 100))
        with self.assertRaises(ValueError):
            self.inventory.add_part(Part(1, "Brick", "Red", 100))

    def test_adjust_stock(self):
        self.inventory.add_part(Part(1, "Brick", "Red", 100))
        self.inventory.adjust_stock(1, -20)
        self.assertEqual(self.inventory.parts[1].quantity, 80)

    def test_insufficient_stock(self):
        self.inventory.add_part(Part(1, "Brick", "Red", 100))
        with self.assertRaises(ValueError):
            self.inventory.adjust_stock(1, -200)

    def test_undo(self):
        self.inventory.add_part(Part(1, "Brick", "Red", 100))
        self.inventory.adjust_stock(1, 50)
        self.inventory.undo()
        self.assertEqual(self.inventory.parts[1].quantity, 100)

    def test_persistence(self):
        self.inventory.add_part(Part(1, "Brick", "Red", 100))
        loaded = Inventory(self.db)
        self.assertEqual(loaded.parts[1].quantity, 100)

    def test_persistent_undo(self):
        self.inventory.add_part(Part(1, "Brick", "Red", 100))
        self.inventory.adjust_stock(1, 50)

        loaded = Inventory(self.db)
        loaded.undo()

        self.assertEqual(loaded.parts[1].quantity, 100)
        self.assertEqual(Inventory(self.db).parts[1].quantity, 100)

    def test_order_queue(self):
        self.inventory.add_part(Part(1, "Brick", "Red", 100))

        queue = OrderQueue()
        queue.add_order(1, 30)
        queue.add_order(1, 20)

        queue.process_order(self.inventory)
        self.assertEqual(self.inventory.parts[1].quantity, 70)

        queue.process_order(self.inventory)
        self.assertEqual(self.inventory.parts[1].quantity, 50)

    def test_invalid_order(self):
        queue = OrderQueue()
        with self.assertRaises(ValueError):
            queue.add_order(1, -10)

if __name__ == "__main__":
    unittest.main()