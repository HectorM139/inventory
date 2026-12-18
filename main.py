from database import Database
from inventory import Inventory

db = Database()
inventory = Inventory(db)

for part in inventory.parts.values():
    print(part.name, part.quantity)