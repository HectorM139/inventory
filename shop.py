import os
from collections import Counter
from flask import Flask, jsonify, request, render_template
from database import Database
from orders import PersistentOrderQueue
from recipes import PRODUCTS

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16384

DB_PATH = os.getenv("SHOP_DB_PATH", "inventory.db")


@app.route("/")
def storefront():
    return render_template(
        "shop.html",
        demo_checkout=os.getenv("SHOP_DEMO_CHECKOUT") == "1"
    )


@app.route("/api/products")
def get_products():
    db = Database(DB_PATH)

    try:
        queue = PersistentOrderQueue(db)
        available = queue.available_products()

        return jsonify([
            {
                "id": product,
                "name": product.title(),
                "pieces": sum(item[3] for item in recipe),
                "available": available[product]
            }
            for product, recipe in PRODUCTS.items()
        ])

    finally:
        db.conn.close()


@app.route("/api/checkout", methods=["POST"])
def checkout():

    if os.getenv("SHOP_DEMO_CHECKOUT") != "1":
        return jsonify({
            "error": "Checkout is not yet available"
        }), 503

    db = Database(DB_PATH)

    try:
        data = request.get_json(silent=True)

        if not isinstance(data, dict):
            raise ValueError("Invalid cart")

        cart = data.get("cart")

        if not isinstance(cart, list) or not cart:
            raise ValueError("Cart is empty")

        quantities = Counter()

        for item in cart:
            if not isinstance(item, dict):
                raise ValueError("Invalid cart item")

            product = item.get("product")
            quantity = item.get("quantity")

            if not isinstance(product, str) or product not in PRODUCTS:
                raise ValueError("Unknown product")

            if type(quantity) is not int or quantity < 1:
                raise ValueError("Invalid quantity")

            quantities[product] += quantity

            if quantities[product] > 100:
                raise ValueError("Quantity limit exceeded")

        requirements = Counter()

        for product, quantity in quantities.items():
            for part_id, _, _, required in PRODUCTS[product]:
                requirements[part_id] += required * quantity

        queue = PersistentOrderQueue(db)
        conn = db.conn

        with conn:
            conn.execute("BEGIN IMMEDIATE")

            available = queue.available_stock()

            for part_id, required in requirements.items():
                if available.get(part_id, 0) < required:
                    raise ValueError(
                        "Insufficient stock for your cart"
                    )

            order_ids = []

            for product, quantity in quantities.items():

                cursor = conn.execute("""
                    INSERT INTO orders (product, quantity)
                    VALUES (?, ?)
                """, (product, quantity))

                order_id = cursor.lastrowid
                order_ids.append(order_id)

                conn.executemany("""
                    INSERT INTO order_items
                    (order_id, part_id, quantity)
                    VALUES (?, ?, ?)
                """, [
                    (order_id, part_id, required * quantity)
                    for part_id, _, _, required in PRODUCTS[product]
                ])

        return jsonify({
            "message": "Demo order placed successfully",
            "order_ids": order_ids
        }), 201

    except (ValueError, KeyError, TypeError) as e:
        return jsonify({"error": str(e)}), 400

    finally:
        db.conn.close()


if __name__ == "__main__":
    app.run(port=5002)