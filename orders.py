from collections import deque

class OrderQueue:
    def __init__(self):
        self.orders = deque()

    def add_order(self, part_id, quantity):
        if quantity <= 0:
            raise ValueError("Invalid order quantity")

        self.orders.append((part_id, quantity))

    def process_order(self, inventory):
        if self.orders:
            part_id, quantity = self.orders[0]
            inventory.adjust_stock(part_id, -quantity)
            self.orders.popleft()


class PersistentOrderQueue:
    def __init__(self, db):
        self.db = db

        self.db.conn.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                part_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL CHECK(quantity > 0),
                status TEXT NOT NULL DEFAULT 'pending'
            )
        """)
        self.db.conn.commit()

    def add_order(self, part_id, quantity):
        if type(quantity) is not int or quantity <= 0:
            raise ValueError("Invalid order quantity")

        with self.db.conn:
            self.db.conn.execute("BEGIN IMMEDIATE")

            part = self.db.conn.execute(
                "SELECT part_id FROM parts WHERE part_id = ?",
                (part_id,)
            ).fetchone()

            if not part:
                raise ValueError("Part not found")

            self.db.conn.execute(
                "INSERT INTO orders (part_id, quantity) VALUES (?, ?)",
                (part_id, quantity)
            )

    def get_orders(self):
        return self.db.conn.execute(
            "SELECT * FROM orders ORDER BY id"
        ).fetchall()

    def process_order(self):
        with self.db.conn:
            self.db.conn.execute("BEGIN IMMEDIATE")

            order = self.db.conn.execute("""
                SELECT id, part_id, quantity FROM orders
                WHERE status = 'pending'
                ORDER BY id LIMIT 1
            """).fetchone()

            if not order:
                return None

            order_id, part_id, quantity = order

            result = self.db.conn.execute("""
                UPDATE parts SET quantity = quantity - ?
                WHERE part_id = ? AND quantity >= ?
            """, (quantity, part_id, quantity))

            if result.rowcount == 0:
                raise ValueError("Insufficient stock or missing part")

            self.db.conn.execute(
                "UPDATE orders SET status = 'completed' WHERE id = ?",
                (order_id,)
            )

            self.db.conn.execute("DELETE FROM history")

            return order_id