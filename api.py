import json
import os
from flask import Flask, jsonify, request, render_template
from contextlib import contextmanager
from database import Database
from inventory import Inventory
from part import Part
from orders import PersistentOrderQueue
from recipes import PRODUCTS

app = Flask(__name__)


@contextmanager
def session(write=False):
    db = Database(os.getenv("INVENTORY_DB_PATH", "inventory.db"))

    try:
        queue = PersistentOrderQueue(db) if write else None

        with db.conn:
            if write:
                db.conn.execute("BEGIN IMMEDIATE")

            yield Inventory(db), queue

    finally:
        db.conn.close()


@contextmanager
def order_session():
    db = Database(os.getenv("INVENTORY_DB_PATH", "inventory.db"))

    try:
        yield PersistentOrderQueue(db)
    finally:
        db.conn.close()


def part_reserved(conn, part_id):
    return bool(conn.execute("""
        SELECT EXISTS (
            SELECT 1 FROM orders
            WHERE part_id = ?
            AND status IN ('pending', 'awaiting_payment')

            UNION ALL

            SELECT 1 FROM order_items i
            JOIN orders o ON o.id = i.order_id
            WHERE i.part_id = ?
            AND o.status IN ('pending', 'awaiting_payment')
        )
    """, (part_id, part_id)).fetchone()[0])


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/parts", methods=["GET"])
def get_parts():
    with order_session() as queue:
        with queue.conn:
            queue.conn.execute("BEGIN")

            available = queue.available_stock()

            parts = [
                {
                    "part_id": row[0],
                    "name": row[1],
                    "color": row[2],
                    "quantity": row[3],
                    "available": available.get(row[0], 0),
                    "reserved": row[3] - available.get(row[0], 0)
                }
                for row in queue.db.get_parts()
            ]

            return jsonify(parts)


@app.route("/parts", methods=["POST"])
def add_part():
    try:
        part = Part(**request.get_json(silent=True))

        with session(write=True) as (inventory, queue):
            inventory.add_part(part)

        return jsonify(vars(part)), 201

    except (ValueError, TypeError) as e:
        return jsonify({"error": str(e)}), 400


@app.route("/parts/<int:part_id>", methods=["PATCH"])
def update_stock(part_id):
    try:
        data = request.get_json(silent=True)
        amount = data["amount"]

        if type(amount) is not int:
            raise ValueError("Invalid amount")

        with session(write=True) as (inventory, queue):

            if part_id not in inventory.parts:
                return jsonify({"error": "Part not found"}), 404

            available = queue.available_stock().get(part_id, 0)

            if amount < 0 and -amount > available:
                return jsonify({
                    "error": "Stock is reserved"
                }), 409

            inventory.adjust_stock(part_id, amount)

            return jsonify(vars(inventory.parts[part_id]))

    except (KeyError, ValueError, TypeError) as e:
        return jsonify({"error": str(e)}), 400


@app.route("/parts/<int:part_id>", methods=["DELETE"])
def delete_part(part_id):
    with session(write=True) as (inventory, queue):

        if part_id not in inventory.parts:
            return jsonify({"error": "Part not found"}), 404

        conn = inventory.db.conn

        if part_reserved(conn, part_id):
            return jsonify({
                "error": "Part is reserved"
            }), 409

        inventory.db.delete_part(part_id, commit=False)
        conn.execute("DELETE FROM history")

        return jsonify({"message": "Part deleted"})


@app.route("/parts", methods=["DELETE"])
def delete_all_parts():
    data = request.get_json(silent=True)

    if not isinstance(data, dict) or data.get("confirm") != "DELETE":
        return jsonify({"error": "Confirmation required"}), 400

    with session(write=True) as (inventory, queue):
        conn = inventory.db.conn

        pending = conn.execute("""
            SELECT COUNT(*) FROM orders
            WHERE status IN ('pending', 'awaiting_payment')
        """).fetchone()[0]

        if pending:
            return jsonify({
                "error": "Resolve active orders before deleting inventory"
            }), 409

        deleted = conn.execute("DELETE FROM parts").rowcount
        conn.execute("DELETE FROM history")

        return jsonify({
            "message": f"Deleted {deleted} parts"
        })


@app.route("/undo", methods=["POST"])
def undo():
    with session(write=True) as (inventory, queue):

        if not inventory.history:
            return jsonify({"error": "Nothing to undo"}), 400

        action, part_id, amount = inventory.history[-1]

        if action == "add" and part_reserved(
            inventory.db.conn, part_id
        ):
            return jsonify({
                "error": "Part is reserved"
            }), 409

        if action == "adjust" and amount > 0:
            available = queue.available_stock().get(part_id, 0)

            if amount > available:
                return jsonify({
                    "error": "Cannot undo reserved stock"
                }), 409

        inventory.undo()

        return jsonify({"message": "Undo successful"})


def restock_kit(product):
    if product not in PRODUCTS:
        return jsonify({"error": "Unknown product"}), 404

    data = request.get_json(silent=True)

    if data is None:
        data = {}

    if not isinstance(data, dict):
        return jsonify({"error": "Invalid request"}), 400

    quantity = data.get("quantity", 1)

    if type(quantity) is not int or quantity <= 0:
        return jsonify({"error": "Invalid quantity"}), 400

    recipe = [
        (part_id, name, color, required * quantity)
        for part_id, name, color, required in PRODUCTS[product]
    ]

    with session(write=True) as (inventory, queue):
        conn = inventory.db.conn

        conn.executemany("""
            INSERT INTO parts (part_id, name, color, quantity)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(part_id) DO UPDATE SET
                quantity = parts.quantity + excluded.quantity
        """, recipe)

        conn.execute("DELETE FROM history")

    return jsonify({
        "message": f"Added parts for {quantity} {product} kit(s)"
    })


@app.route("/walker", methods=["POST"])
def add_walker():
    return restock_kit("walker")


@app.route("/helicopter", methods=["POST"])
def add_helicopter():
    return restock_kit("helicopter")


@app.route("/products", methods=["GET"])
def get_products():
    with order_session() as queue:
        available = queue.available_products()

        return jsonify([
            {
                "id": product,
                "name": product.title(),
                "available": available[product],
                "pieces": sum(item[3] for item in recipe),
                "unique_parts": len(recipe)
            }
            for product, recipe in PRODUCTS.items()
        ])


@app.route("/orders", methods=["GET"])
def get_orders():
    with order_session() as queue:
        return jsonify(queue.get_order_details())


@app.route("/orders", methods=["POST"])
def add_order():
    try:
        data = request.get_json(silent=True)

        with order_session() as queue:
            order_id = queue.add_product_order(
                data["product"],
                data["quantity"]
            )

        return jsonify({
            "message": "Order created",
            "order_id": order_id
        }), 201

    except (ValueError, KeyError, TypeError) as e:
        return jsonify({"error": str(e)}), 400


@app.route("/orders/process", methods=["POST"])
def process_order():
    try:
        with order_session() as queue:
            order_id = queue.process_order()

        if order_id is None:
            return jsonify({"error": "No ready orders"}), 400

        return jsonify({
            "message": f"Order #{order_id} completed",
            "completed_order": order_id
        })

    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/orders/<int:order_id>/cancel", methods=["POST"])
def cancel_order(order_id):
    try:
        with order_session() as queue:
            queue.cancel_order(order_id)

        return jsonify({"message": "Order cancelled"})

    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/orders", methods=["DELETE"])
def clear_orders():
    data = request.get_json(silent=True)

    if not isinstance(data, dict) or data.get("confirm") != "CLEAR":
        return jsonify({"error": "Confirmation required"}), 400

    with order_session() as queue:
        deleted = queue.clear_orders()

    return jsonify({
        "message": f"Cleared {deleted} manual orders. Payment orders preserved."
    })


@app.route("/payments", methods=["GET"])
def get_payments():
    with order_session() as queue:

        if not queue.payment_table_exists():
            return jsonify([])

        rows = queue.conn.execute("""
            SELECT id, stripe_session, amount, status,
                   customer_details, shipping_details,
                   created_at
            FROM payments
            ORDER BY created_at DESC
        """).fetchall()

        return jsonify([
            {
                "id": row[0],
                "stripe_session": row[1],
                "amount": row[2],
                "status": row[3],
                "customer": json.loads(row[4] or "{}"),
                "shipping": json.loads(row[5] or "{}"),
                "created_at": row[6]
            }
            for row in rows
        ])


if __name__ == "__main__":
    app.run(port=5001)
    