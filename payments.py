import os
import uuid
import json
import stripe
from collections import Counter
from recipes import PRODUCTS


# Temporary TEST prices in cents.
PRICES = {
    "walker": 1999,
    "helicopter": 2999
}


def configured():
    return (
        os.getenv("SHOP_PAYMENT_MODE") == "test"
        and os.getenv("STRIPE_SECRET_KEY", "").startswith("sk_test_")
        and os.getenv("STRIPE_WEBHOOK_SECRET", "").startswith("whsec_")
    )


def initialize(conn):
    with conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS payments (
                id TEXT PRIMARY KEY,
                stripe_session TEXT UNIQUE,
                amount INTEGER NOT NULL,
                status TEXT NOT NULL,
                customer_details TEXT,
                shipping_details TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS payment_orders (
                payment_id TEXT NOT NULL,
                order_id INTEGER NOT NULL UNIQUE,
                PRIMARY KEY (payment_id, order_id),
                FOREIGN KEY (payment_id) REFERENCES payments(id),
                FOREIGN KEY (order_id) REFERENCES orders(id)
            )
        """)


def validate_cart(cart):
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

    return quantities


def create_checkout(queue, cart):
    if not configured():
        raise ValueError("Payment processing is not configured")

    quantities = validate_cart(cart)

    conn = queue.conn
    initialize(conn)

    payment_id = str(uuid.uuid4())
    requirements = Counter()

    amount = sum(
        PRICES[product] * quantity
        for product, quantity in quantities.items()
    )

    for product, quantity in quantities.items():
        for part_id, _, _, required in PRODUCTS[product]:
            requirements[part_id] += required * quantity

    with conn:
        conn.execute("BEGIN IMMEDIATE")

        available = queue.available_stock()

        for part_id, required in requirements.items():
            if available.get(part_id, 0) < required:
                raise ValueError("Insufficient inventory")

        conn.execute("""
            INSERT INTO payments (id, amount, status)
            VALUES (?, ?, 'awaiting_payment')
        """, (payment_id, amount))

        for product, quantity in quantities.items():

            cursor = conn.execute("""
                INSERT INTO orders (product, quantity, status)
                VALUES (?, ?, 'awaiting_payment')
            """, (product, quantity))

            order_id = cursor.lastrowid

            conn.execute("""
                INSERT INTO payment_orders
                (payment_id, order_id)
                VALUES (?, ?)
            """, (payment_id, order_id))

            conn.executemany("""
                INSERT INTO order_items
                (order_id, part_id, quantity)
                VALUES (?, ?, ?)
            """, [
                (order_id, part_id, required * quantity)
                for part_id, _, _, required in PRODUCTS[product]
            ])

    stripe.api_key = os.environ["STRIPE_SECRET_KEY"]

    base_url = os.getenv(
        "SHOP_BASE_URL",
        "http://localhost:5002"
    ).rstrip("/")

    try:
        session = stripe.checkout.Session.create(
            mode="payment",
            allowed_payment_method_types=["card"],
            line_items=[
                {
                    "price_data": {
                        "currency": "usd",
                        "product_data": {
                            "name": product.title()
                        },
                        "unit_amount": PRICES[product]
                    },
                    "quantity": quantity
                }
                for product, quantity in quantities.items()
            ],
            shipping_address_collection={
                "allowed_countries": ["US"]
            },
            metadata={"payment_id": payment_id},
            success_url=base_url + "/?payment=success",
            cancel_url=base_url + "/?payment=cancelled",
            idempotency_key=payment_id
        )

    except stripe.StripeError:
        cancel_payment(conn, payment_id)
        raise

    with conn:
        conn.execute("""
            UPDATE payments
            SET stripe_session = ?
            WHERE id = ?
        """, (session.id, payment_id))

    return session.url


def cancel_payment(conn, payment_id):
    with conn:
        conn.execute("BEGIN IMMEDIATE")

        result = conn.execute("""
            UPDATE payments SET status = 'cancelled'
            WHERE id = ? AND status = 'awaiting_payment'
        """, (payment_id,))

        if result.rowcount:
            conn.execute("""
                UPDATE orders SET status = 'cancelled'
                WHERE status = 'awaiting_payment'
                AND id IN (
                    SELECT order_id FROM payment_orders
                    WHERE payment_id = ?
                )
            """, (payment_id,))


def handle_event(conn, payload, signature):
    if not configured():
        raise ValueError("Payments not configured")

    event = stripe.Webhook.construct_event(
        payload,
        signature,
        os.environ["STRIPE_WEBHOOK_SECRET"]
    )

    if event["livemode"]:
        raise ValueError("Live payments are disabled")

    event_type = event["type"]

    if event_type not in (
        "checkout.session.completed",
        "checkout.session.expired",
        "checkout.session.async_payment_succeeded",
        "checkout.session.async_payment_failed"
    ):
        return

    session = event["data"]["object"].to_dict()

    payment_id = session.get("metadata", {}).get("payment_id")

    if not payment_id:
        return

    initialize(conn)

    if event_type in (
        "checkout.session.expired",
        "checkout.session.async_payment_failed"
    ):
        cancel_payment(conn, payment_id)
        return

    if session.get("payment_status") != "paid":
        return

    with conn:
        conn.execute("BEGIN IMMEDIATE")

        payment = conn.execute("""
            SELECT amount, status, stripe_session
            FROM payments
            WHERE id = ?
        """, (payment_id,)).fetchone()

        if not payment:
            raise ValueError("Payment not found")

        amount, status, session_id = payment

        if session_id and session_id != session["id"]:
            raise ValueError("Invalid checkout session")

        if session["amount_total"] != amount:
            raise ValueError("Incorrect payment amount")

        if session["currency"] != "usd":
            raise ValueError("Incorrect currency")

        if status == "paid":
            return

        if status != "awaiting_payment":
            raise ValueError("Unexpected payment status")

        shipping = (
            session.get("collected_information", {}) or {}
        ).get("shipping_details")

        if not shipping:
            shipping = session.get("shipping_details", {})

        conn.execute("""
            UPDATE payments
            SET status = 'paid',
                stripe_session = ?,
                customer_details = ?,
                shipping_details = ?
            WHERE id = ?
        """, (
            session["id"],
            json.dumps(session.get("customer_details", {})),
            json.dumps(shipping),
            payment_id
        ))

        conn.execute("""
            UPDATE orders
            SET status = 'pending'
            WHERE status = 'awaiting_payment'
            AND id IN (
                SELECT order_id FROM payment_orders
                WHERE payment_id = ?
            )
        """, (payment_id,))

    