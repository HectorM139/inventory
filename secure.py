import os
from flask import request, Response
from werkzeug.security import check_password_hash
from api import app

USERNAME = os.environ["INVENTORY_ADMIN"]
PASSWORD_HASH = os.environ["INVENTORY_PASSWORD_HASH"]
ORIGIN = os.environ["INVENTORY_ORIGIN"]

@app.before_request
def authenticate():
    auth = request.authorization

    if not (
        auth
        and auth.type == "basic"
        and auth.username == USERNAME
        and check_password_hash(PASSWORD_HASH, auth.password or "")
    ):
        return Response(
            "Authentication required",
            401,
            {"WWW-Authenticate": 'Basic realm="Inventory"'}
        )

    if request.method in ("POST", "PATCH", "DELETE", "PUT"):
        if request.headers.get("Origin") != ORIGIN:
            return Response("Forbidden origin", 403)

@app.after_request
def prevent_caching(response):
    response.headers["Cache-Control"] = "no-store"
    return response
