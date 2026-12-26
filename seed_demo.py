"""Create a fresh isolated stock database. Never overwrites an existing file."""
from pathlib import Path
from collections import Counter
from database import Database
from recipes import PRODUCTS
import os

path = Path("demo_inventory.db")
# Exclusive creation prevents accidental overwrite of an existing database.
with path.open("xb"):
    pass
db = None
try:
    db = Database(str(path))
    quantity = Counter()
    details = {}
    for recipe in PRODUCTS.values():
        for part_id, name, color, required in recipe:
            quantity[part_id] += required * 20
            details[part_id] = name, color
    with db.conn:
        db.conn.executemany(
            "INSERT INTO parts(part_id,name,color,quantity) VALUES(?,?,?,?)",
            [(pid, *details[pid], qty) for pid, qty in quantity.items()]
        )
    print(f"Created {path} with enough parts for 20 of each kit.")
except Exception:
    print("Seeding failed. Inspect the newly created demo database before retrying.")
    raise
finally:
    if db:
        db.conn.close()
