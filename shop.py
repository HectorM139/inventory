import os
import stripe
from collections import Counter
from flask import Flask, jsonify, request, render_template
from database import Database
from orders import PersistentOrderQueue
from recipes import PRODUCTS
import payments

app = Flask(__name__)

app.config["MAX_CONTENT_LENGTH"] = 65536

DB_PATH = os.getenv("SHOP_DB_PATH", "inventory.db")


def demo_enabled():
    return os.getenv("SHOP_DEMO_CHECKOUT") == "1"


@app.route("/")
def storefront():
    return render_template(
        "shop.html",
        demo_checkout=demo_enabled(),
        payment_checkout=payments.configured()
    )


@app.route("/api/products")
def get_products():
    db = Database(DB_PATH)

    try:
        queue = PersistentOrderQueue(db)
        available = queue.available_products()

        show_prices = payments.configured() or demo_enabled()

        return jsonify([
            {
                "id": product,
                "name": product.title(),
                "pieces": sum(item[3] for item in recipe),
                "available": available[product],
                "price_cents": (
                    payments.PRICES[product]
                    if show_prices else None
                )
            }
            for product, recipe in PRODUCTS.items()
        ])

    finally:
        db.conn.close()


def demo_checkout(queue, cart):
    quantities = payments.validate_cart(cart)
    requirements = Counter()

    for product, quantity in quantities.items():
        for part_id, _, _, required in PRODUCTS[product]:
            requirements[part_id] += required * quantity

    conn = queue.conn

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

    return order_ids


@app.route("/api/checkout", methods=["POST"])
def checkout():

    if not payments.configured() and not demo_enabled():
        return jsonify({
            "error": "Checkout is not yet available"
        }), 503

    db = Database(DB_PATH)

    try:
        data = request.get_json(silent=True)

        if not isinstance(data, dict):
            raise ValueError("Invalid cart")

        cart = data.get("cart")
        queue = PersistentOrderQueue(db)

        if payments.configured():
            checkout_url = payments.create_checkout(queue, cart)

            return jsonify({
                "checkout_url": checkout_url
            }), 201

        order_ids = demo_checkout(queue, cart)

        return jsonify({
            "message": "Demo order placed",
            "order_ids": order_ids
        }), 201

    except (ValueError, KeyError, TypeError) as e:
        return jsonify({"error": str(e)}), 400

    except stripe.StripeError as e:
        app.logger.warning(
            "Stripe error: %s | Code: %s | Parameter: %s",
            e.user_message,
            getattr(e, "code", None),
            getattr(e, "param", None)
        )

        return jsonify({
            "error": "Payment service unavailable"
        }), 502

    finally:
        db.conn.close()


@app.route("/api/webhook", methods=["POST"])
def webhook():

    if not payments.configured():
        return jsonify({
            "error": "Payments are not configured"
        }), 503

    payload = request.get_data()
    signature = request.headers.get("Stripe-Signature", "")

    db = Database(DB_PATH)

    try:
        PersistentOrderQueue(db)

        payments.handle_event(
            db.conn,
            payload,
            signature
        )

        return jsonify({"received": True}), 200

    except (ValueError, stripe.SignatureVerificationError):
        return jsonify({"error": "Invalid payment event"}), 400

    finally:
        db.conn.close()


if __name__ == "__main__":
    app.run(port=5002)