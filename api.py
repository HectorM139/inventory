from flask import Flask, jsonify, request, render_template
from contextlib import contextmanager
from database import Database
from inventory import Inventory
from part import Part
from orders import PersistentOrderQueue

app = Flask(__name__)

@contextmanager
def session(write=False):
    db = Database()
    try:
        with db.conn:
            if write:
                db.conn.execute("BEGIN IMMEDIATE")
            yield Inventory(db)
    finally:
        db.conn.close()

@contextmanager
def order_session():
    db = Database()
    try:
        yield PersistentOrderQueue(db)
    finally:
        db.conn.close()

@app.route("/")
def home():
    return render_template("index.html")

@app.route("/parts", methods=["GET"])
def get_parts():
    with session() as inventory:
        return jsonify([vars(p) for p in inventory.parts.values()])

@app.route("/parts", methods=["POST"])
def add_part():
    try:
        part = Part(**request.get_json(silent=True))

        with session(write=True) as inventory:
            inventory.add_part(part)

        return jsonify(vars(part)), 201

    except (ValueError, TypeError) as e:
        return jsonify({"error": str(e)}), 400

@app.route("/parts/<int:part_id>", methods=["PATCH"])
def update_stock(part_id):
    try:
        data = request.get_json(silent=True)

        with session(write=True) as inventory:
            inventory.adjust_stock(part_id, data["amount"])
            return jsonify(vars(inventory.parts[part_id]))

    except (KeyError, ValueError, TypeError) as e:
        return jsonify({"error": str(e)}), 400

@app.route("/parts/<int:part_id>", methods=["DELETE"])
def delete_part(part_id):
    with session(write=True) as inventory:
        if part_id not in inventory.parts:
            return jsonify({"error": "Part not found"}), 404

        inventory.db.delete_part(part_id, commit=False)
        inventory.db.conn.execute("DELETE FROM history")

        return jsonify({"message": "Part deleted"})


@app.route("/parts", methods=["DELETE"])
def delete_all_parts():
    data = request.get_json(silent=True)

    if not isinstance(data, dict) or data.get("confirm") != "DELETE":
        return jsonify({"error": "Confirmation required"}), 400

    with session(write=True) as inventory:
        conn = inventory.db.conn

        orders_exist = conn.execute("""
            SELECT name FROM sqlite_master
            WHERE type = 'table' AND name = 'orders'
        """).fetchone()

        if orders_exist:
            pending = conn.execute("""
                SELECT COUNT(*) FROM orders
                WHERE status = 'pending'
            """).fetchone()[0]

            if pending:
                return jsonify({
                    "error": "Process pending orders before deleting inventory"
                }), 409

        deleted = conn.execute("DELETE FROM parts").rowcount
        conn.execute("DELETE FROM history")

        return jsonify({"message": f"Deleted {deleted} parts"})

@app.route("/undo", methods=["POST"])
def undo():
    with session(write=True) as inventory:
        if not inventory.history:
            return jsonify({"error": "Nothing to undo"}), 400

        inventory.undo()
        return jsonify({"message": "Undo successful"})

@app.route("/walker", methods=["POST"])
def add_walker():
    from recipes import WALKER

    with session(write=True) as inventory:
        inventory.db.conn.executemany("""
            INSERT INTO parts VALUES (?, ?, ?, ?)
            ON CONFLICT(part_id) DO UPDATE SET
                quantity = parts.quantity + excluded.quantity
        """, WALKER)

        inventory.db.conn.execute("DELETE FROM history")

        return jsonify({"message": "Walker parts added"})

@app.route("/orders", methods=["GET"])
def get_orders():
    with order_session() as queue:
        return jsonify([
            {
                "id": row[0],
                "part_id": row[1],
                "quantity": row[2],
                "status": row[3]
            }
            for row in queue.get_orders()
        ])

@app.route("/orders", methods=["POST"])
def add_order():
    try:
        data = request.get_json(silent=True)

        with order_session() as queue:
            queue.add_order(data["part_id"], data["quantity"])

        return jsonify({"message": "Order added"}), 201

    except (ValueError, KeyError, TypeError) as e:
        return jsonify({"error": str(e)}), 400

@app.route("/orders/process", methods=["POST"])
def process_order():
    try:
        with order_session() as queue:
            order_id = queue.process_order()

        if order_id is None:
            return jsonify({"error": "No pending orders"}), 400

        return jsonify({"completed_order": order_id})

    except ValueError as e:
        return jsonify({"error": str(e)}), 400

if __name__ == "__main__":
    app.run(port=5001)