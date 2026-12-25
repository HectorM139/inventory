from collections import deque
from recipes import PRODUCTS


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
        self.conn = db.conn

        self.conn.execute("PRAGMA foreign_keys = ON")

        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")

            columns = [
                row[1] for row in self.conn.execute(
                    "PRAGMA table_info(orders)"
                )
            ]

            legacy = columns and "product" not in columns

            if legacy:
                self.conn.execute(
                    "ALTER TABLE orders RENAME TO orders_legacy"
                )

            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    part_id INTEGER,
                    product TEXT,
                    quantity INTEGER NOT NULL CHECK(quantity > 0),
                    status TEXT NOT NULL DEFAULT 'pending',
                    CHECK (
                        (part_id IS NOT NULL AND product IS NULL)
                        OR
                        (part_id IS NULL AND product IS NOT NULL)
                    )
                )
            """)

            if legacy:
                self.conn.execute("""
                    INSERT INTO orders (id, part_id, quantity, status)
                    SELECT id, part_id, quantity, status
                    FROM orders_legacy
                """)

                self.conn.execute("DROP TABLE orders_legacy")

            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS order_items (
                    order_id INTEGER NOT NULL,
                    part_id INTEGER NOT NULL,
                    quantity INTEGER NOT NULL CHECK(quantity > 0),
                    PRIMARY KEY (order_id, part_id),
                    FOREIGN KEY (order_id)
                    REFERENCES orders(id) ON DELETE CASCADE
                )
            """)

    def payment_table_exists(self):
        return bool(self.conn.execute("""
            SELECT name FROM sqlite_master
            WHERE type = 'table'
            AND name = 'payment_orders'
        """).fetchone())

    def available_stock(self):
        rows = self.conn.execute("""
            SELECT
                p.part_id,
                p.quantity - COALESCE(r.reserved, 0)
            FROM parts p

            LEFT JOIN (
                SELECT part_id, SUM(quantity) AS reserved

                FROM (
                    SELECT part_id, quantity
                    FROM orders
                    WHERE status IN (
                        'pending', 'awaiting_payment'
                    )
                    AND part_id IS NOT NULL

                    UNION ALL

                    SELECT i.part_id, i.quantity
                    FROM order_items i
                    JOIN orders o ON o.id = i.order_id
                    WHERE o.status IN (
                        'pending', 'awaiting_payment'
                    )
                )

                GROUP BY part_id
            ) r ON p.part_id = r.part_id
        """).fetchall()

        return {
            part_id: max(0, qty)
            for part_id, qty in rows
        }

    def available_products(self):
        stock = self.available_stock()

        return {
            product: min(
                stock.get(part_id, 0) // required
                for part_id, _, _, required in recipe
            )
            for product, recipe in PRODUCTS.items()
        }

    def add_order(self, part_id, quantity):
        if type(quantity) is not int or quantity <= 0:
            raise ValueError("Invalid order quantity")

        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")

            part = self.conn.execute(
                "SELECT part_id FROM parts WHERE part_id = ?",
                (part_id,)
            ).fetchone()

            if not part:
                raise ValueError("Part not found")

            self.conn.execute("""
                INSERT INTO orders (part_id, quantity)
                VALUES (?, ?)
            """, (part_id, quantity))

    def add_product_order(self, product, quantity):
        if product not in PRODUCTS:
            raise ValueError("Unknown product")

        if type(quantity) is not int or quantity <= 0:
            raise ValueError("Invalid order quantity")

        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")

            stock = self.available_stock()

            requirements = [
                (part_id, required * quantity)
                for part_id, _, _, required in PRODUCTS[product]
            ]

            for part_id, required in requirements:
                if stock.get(part_id, 0) < required:
                    raise ValueError(
                        f"Insufficient stock for part {part_id}"
                    )

            cursor = self.conn.execute("""
                INSERT INTO orders (product, quantity)
                VALUES (?, ?)
            """, (product, quantity))

            order_id = cursor.lastrowid

            self.conn.executemany("""
                INSERT INTO order_items
                (order_id, part_id, quantity)
                VALUES (?, ?, ?)
            """, [
                (order_id, part_id, required)
                for part_id, required in requirements
            ])

            return order_id

    def get_orders(self):
        return self.conn.execute("""
            SELECT id, part_id, quantity, status
            FROM orders
            ORDER BY id
        """).fetchall()

    def get_order_details(self):
        if self.payment_table_exists():
            rows = self.conn.execute("""
                SELECT o.id, o.part_id, o.product,
                       o.quantity, o.status, p.payment_id

                FROM orders o
                LEFT JOIN payment_orders p
                    ON o.id = p.order_id

                ORDER BY o.id
            """).fetchall()

        else:
            rows = self.conn.execute("""
                SELECT id, part_id, product,
                       quantity, status, NULL
                FROM orders
                ORDER BY id
            """).fetchall()

        return [
            {
                "id": row[0],
                "part_id": row[1],
                "product": row[2],
                "quantity": row[3],
                "status": row[4],
                "payment_id": row[5]
            }
            for row in rows
        ]

    def cancel_order(self, order_id):
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")

            if self.payment_table_exists():

                linked = self.conn.execute("""
                    SELECT order_id
                    FROM payment_orders
                    WHERE order_id = ?
                """, (order_id,)).fetchone()

                if linked:
                    raise ValueError(
                        "Payment-linked orders require payment cancellation"
                    )

            cursor = self.conn.execute("""
                UPDATE orders
                SET status = 'cancelled'
                WHERE id = ? AND status = 'pending'
            """, (order_id,))

            if cursor.rowcount == 0:
                raise ValueError("Pending order not found")

    def clear_orders(self):
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")

            if self.payment_table_exists():
                cursor = self.conn.execute("""
                    DELETE FROM orders
                    WHERE id NOT IN (
                        SELECT order_id FROM payment_orders
                    )
                """)

            else:
                cursor = self.conn.execute("DELETE FROM orders")

            return cursor.rowcount

    def process_order(self):
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")

            order = self.conn.execute("""
                SELECT id, part_id, product, quantity
                FROM orders
                WHERE status = 'pending'
                ORDER BY id
                LIMIT 1
            """).fetchone()

            if not order:
                return None

            order_id, part_id, product, quantity = order

            if product:
                requirements = self.conn.execute("""
                    SELECT part_id, quantity
                    FROM order_items
                    WHERE order_id = ?
                """, (order_id,)).fetchall()

                if not requirements:
                    raise ValueError("Order has no items")

            else:
                requirements = [(part_id, quantity)]

            for part_id, required in requirements:
                result = self.conn.execute("""
                    UPDATE parts
                    SET quantity = quantity - ?
                    WHERE part_id = ?
                    AND quantity >= ?
                """, (required, part_id, required))

                if result.rowcount == 0:
                    raise ValueError(
                        f"Insufficient stock for part {part_id}"
                    )

            self.conn.execute("""
                UPDATE orders
                SET status = 'completed'
                WHERE id = ?
            """, (order_id,))

            self.conn.execute("DELETE FROM history")

            return order_id
        