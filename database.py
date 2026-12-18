import sqlite3

class Database:
    def __init__(self, path="inventory.db"):
        self.conn = sqlite3.connect(path)

        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS parts (
                part_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                color TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK(quantity >= 0)
            )
        """)

        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action TEXT NOT NULL,
                part_id INTEGER NOT NULL,
                amount INTEGER
            )
        """)

        self.conn.commit()

    def save_part(self, part, commit=True):
        self.conn.execute("""
            INSERT INTO parts VALUES (?, ?, ?, ?)
            ON CONFLICT(part_id) DO UPDATE SET
                name = excluded.name,
                color = excluded.color,
                quantity = excluded.quantity
        """, (part.part_id, part.name, part.color, part.quantity))

        if commit:
            self.conn.commit()

    def get_parts(self):
        return self.conn.execute("SELECT * FROM parts").fetchall()

    def delete_part(self, part_id, commit=True):
        self.conn.execute(
            "DELETE FROM parts WHERE part_id = ?", (part_id,)
        )

        if commit:
            self.conn.commit()

    def push_history(self, action, part_id, amount=None):
        self.conn.execute(
            "INSERT INTO history (action, part_id, amount) VALUES (?, ?, ?)",
            (action, part_id, amount)
        )

    def load_history(self):
        return self.conn.execute(
            "SELECT action, part_id, amount FROM history ORDER BY id"
        ).fetchall()

    def pop_history(self):
        self.conn.execute(
            "DELETE FROM history WHERE id = (SELECT MAX(id) FROM history)"
        )