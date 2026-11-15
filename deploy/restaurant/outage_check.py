"""SCRUM-111 outage check: with the internet cut, orders still reach the kitchen.

Runs inside the in-restaurant server's network with the internet cut
(compose.outage.yml), from the backend image, which has Python and a WebSocket client.
Every request goes through Caddy over HTTPS and is verified against the restaurant's own
root certificate, the way a tablet in the restaurant connects.

Environment: RESTAURANT_URL (https://web in CI), RESTAURANT_ROOT_CERT, RESTAURANT_ID,
STAFF_LOGIN and STAFF_PASSWORD (an owner created for the run).
"""

import inspect
import json
import os
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
import uuid

from websockets.sync.client import connect

BASE = os.environ["RESTAURANT_URL"].rstrip("/")
RESTAURANT = os.environ["RESTAURANT_ID"]
API = f"/api/v1/restaurants/{RESTAURANT}"
TLS = ssl.create_default_context(cafile=os.environ["RESTAURANT_ROOT_CERT"])


def fail(message: str) -> None:
    sys.exit(f"FAIL: {message}")


def internet_is_cut() -> None:
    """Without this, a passing run would prove nothing."""
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        try:
            socket.create_connection((host, port), timeout=3).close()
        except OSError:
            continue
        fail(f"{host}:{port} is reachable, so the internet is not cut")
    print("PASS internet unreachable from the restaurant network")


def request(method: str, path: str, body=None, headers=None, expect=(200,)):
    """One HTTPS request, sent the way the browser app sends it."""
    req = urllib.request.Request(
        BASE + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Origin": BASE, **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, context=TLS, timeout=10) as response:
            status, raw, reply_headers = response.status, response.read(), response.headers
    except urllib.error.HTTPError as error:
        status, raw, reply_headers = error.code, error.read(), error.headers
    if status not in expect:
        fail(f"{method} {path} returned {status}: {raw[:300]!r}")
    is_json = reply_headers.get_content_type() == "application/json"
    return (json.loads(raw) if is_json and raw else raw), reply_headers


def wait_until_served() -> None:
    """Caddy issues its certificate and starts proxying shortly after it starts."""
    error = None
    for _ in range(60):
        try:
            health, _ = request("GET", "/health", expect=(200, 502, 503, 504))
            if isinstance(health, dict) and health.get("status") == "ok":
                print("PASS app server answers over HTTPS with the restaurant's certificate")
                return
        except (OSError, ssl.SSLError) as caught:
            error = caught
        time.sleep(1)
    fail(f"the server never answered over HTTPS: {error}")


def app_is_served() -> None:
    """The staff app itself loads from this computer, not from the internet."""
    page, _ = request("GET", "/")
    if b'id="root"' not in page:
        fail("/ did not return the app page")
    request("GET", "/sw.js")
    print("PASS app page and service worker served locally")


def sign_in() -> str:
    _, headers = request(
        "POST",
        "/api/v1/staff/session",
        {"login": os.environ["STAFF_LOGIN"], "password": os.environ["STAFF_PASSWORD"]},
    )
    for cookie in headers.get_all("Set-Cookie") or []:
        name_value, _, attributes = cookie.partition(";")
        if name_value.startswith("__Host-mezan_session="):
            if "secure" not in attributes.lower():
                fail("the staff session cookie is not marked Secure")
            print("PASS staff signed in over HTTPS (Secure session cookie)")
            return name_value
    fail("sign-in returned no staff session cookie")


def open_station_sockets(cookie: str) -> dict:
    stations, _ = request("GET", f"{API}/stations", headers={"Cookie": cookie})
    if not stations:
        fail("the restaurant has no kitchen stations")
    # websockets 14 renamed ssl_context to ssl; accept either version.
    tls = "ssl" if "ssl" in inspect.signature(connect).parameters else "ssl_context"
    sockets = {}
    for station in stations:
        url = BASE.replace("https://", "wss://", 1) + (
            f"/ws/v1/restaurants/{RESTAURANT}/stations/{station['id']}"
        )
        # A real station screen reconnects on its own; give each one second try too, and
        # report slow handshakes instead of hiding them.
        for attempt in (1, 2):
            started = time.monotonic()
            try:
                sockets[station["id"]] = connect(
                    url,
                    origin=BASE,
                    additional_headers={"Cookie": cookie},
                    open_timeout=20,
                    **{tls: TLS},
                )
            except TimeoutError:
                print(f"WARN station {station['id']} handshake timed out (try {attempt})")
                if attempt == 2:
                    fail(f"station {station['id']} could not connect over wss://")
                continue
            elapsed = time.monotonic() - started
            if elapsed > 2:
                print(f"WARN station {station['id']} took {elapsed:.1f} s to connect")
            break
    print(f"PASS {len(sockets)} kitchen station screens connected over wss://")
    return sockets


def place_order() -> dict:
    menu, _ = request("GET", f"{API}/menu")
    item = next((entry for entry in menu["items"] if entry["available"]), None)
    if item is None:
        fail("no available menu item to order")
    order, _ = request(
        "POST",
        f"{API}/orders",
        {"channel": "takeaway", "lines": [{"menu_item_id": item["id"], "quantity": 1}]},
        headers={"Idempotency-Key": str(uuid.uuid4())},
        expect=(201,),
    )
    print(f"PASS order {order['display_number']} captured with the internet cut")
    return order


def kitchen_receives(sockets: dict, order: dict, cookie: str) -> None:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        for station, ws in sockets.items():
            try:
                event = json.loads(ws.recv(timeout=0.2))
            except TimeoutError:
                continue
            ticket = event.get("ticket") or {}
            if event.get("type") == "ticket.created" and ticket.get("order_id") == order["id"]:
                print(f"PASS kitchen station {station} received the ticket live")
                queue, _ = request(
                    "GET", f"{API}/stations/{station}/queue", headers={"Cookie": cookie}
                )
                if order["id"] not in {entry["order_id"] for entry in queue["tickets"]}:
                    fail("the station queue does not list the order")
                print("PASS the station queue lists the order (REST)")
                return
    fail("no kitchen station received the order within 15 seconds")


def main() -> None:
    internet_is_cut()
    wait_until_served()
    app_is_served()
    cookie = sign_in()
    sockets = open_station_sockets(cookie)
    try:
        kitchen_receives(sockets, place_order(), cookie)
    finally:
        for ws in sockets.values():
            ws.close()
    print("Order capture and kitchen dispatch work on the local network with no internet.")


if __name__ == "__main__":
    main()
