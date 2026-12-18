class Part:
    def __init__(self, part_id, name, color, quantity):
        if type(part_id) is not int or part_id <= 0:
            raise ValueError("Invalid part ID")

        if not isinstance(name, str) or not name.strip():
            raise ValueError("Invalid name")

        if not isinstance(color, str) or not color.strip():
            raise ValueError("Invalid color")

        if type(quantity) is not int or quantity < 0:
            raise ValueError("Invalid quantity")

        self.part_id = part_id
        self.name = name.strip()
        self.color = color.strip()
        self.quantity = quantity