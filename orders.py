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