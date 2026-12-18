from flask import Flask, jsonify, request, render_template
from contextlib import contextmanager
from database import Database
from inventory import Inventory
from part import Part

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
        data = request.get_json(silent=True)
        part = Part(**data)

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

    except KeyError:
        return jsonify({"error": "Part or amount missing"}), 400

    except (ValueError, TypeError) as e:
        return jsonify({"error": str(e)}), 400

@app.route("/parts/<int:part_id>", methods=["DELETE"])
def delete_part(part_id):
    with session(write=True) as inventory:
        if part_id not in inventory.parts:
            return jsonify({"error": "Part not found"}), 404

        inventory.db.delete_part(part_id, commit=False)
        inventory.db.conn.execute("DELETE FROM history")

        return jsonify({"message": "Part deleted"})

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

if __name__ == "__main__":
    app.run(port=5001)