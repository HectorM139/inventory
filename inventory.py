from part import Part

class Inventory:
    def __init__(self, db):
        self.db = db
        self.parts = {row[0]: Part(*row) for row in db.get_parts()}
        self.history = db.load_history()

    def add_part(self, part):
        if part.part_id in self.parts:
            raise ValueError("Part already exists")

        with self.db.conn:
            self.db.save_part(part, commit=False)
            self.db.push_history("add", part.part_id)

        self.parts[part.part_id] = part
        self.history.append(("add", part.part_id, None))

    def adjust_stock(self, part_id, amount):
        part = self.parts[part_id]

        if type(amount) is not int:
            raise ValueError("Invalid amount")

        updated = Part(part_id, part.name, part.color,
                       part.quantity + amount)

        with self.db.conn:
            self.db.save_part(updated, commit=False)
            self.db.push_history("adjust", part_id, amount)

        part.quantity = updated.quantity
        self.history.append(("adjust", part_id, amount))

    def undo(self):
        if not self.history:
            return

        action, part_id, amount = self.history[-1]

        with self.db.conn:
            if action == "add":
                self.db.delete_part(part_id, commit=False)

            elif action == "adjust":
                part = self.parts[part_id]
                updated = Part(part_id, part.name, part.color,
                               part.quantity - amount)

                self.db.save_part(updated, commit=False)

            self.db.pop_history()

        if action == "add":
            del self.parts[part_id]
        else:
            part.quantity = updated.quantity

        self.history.pop()

    def search(self, name):
        return [p for p in self.parts.values()
                if name.lower() in p.name.lower()]

    def filter_color(self, color):
        return [p for p in self.parts.values()
                if p.color.lower() == color.lower()]

    def sort_stock(self):
        return sorted(self.parts.values(),
                      key=lambda p: p.quantity)