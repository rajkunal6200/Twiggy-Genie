"""Use a disposable PostgreSQL database. Creates one test account and order."""
from contextlib import contextmanager
import os, secrets, subprocess, sys, time
import httpx


@contextmanager
def server():
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--port", "8139"])
    try:
        with httpx.Client(base_url="http://127.0.0.1:8139/api/", trust_env=False, timeout=15) as client:
            for _ in range(120):
                if proc.poll() is not None:
                    raise RuntimeError("Server exited")
                try:
                    if client.get("profile").status_code == 401:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(0.2)
            else:
                raise TimeoutError("Server failed to start")
            yield client
    finally:
        proc.terminate()
        proc.wait(timeout=15)


def check():
    assert os.getenv("DATABASE_URL"), "Set DATABASE_URL to an isolated test database"
    creds = dict(email=secrets.token_hex(8)+"@example.invalid", password=secrets.token_urlsafe())
    with server() as c:
        token = c.post("signup", json=dict(**creds, profile={"address":"Test block","budget":900})).raise_for_status().json()["token"]
        c.headers["Authorization"] = "Bearer " + token
        assert c.post("signup", json=dict(**creds,profile={})).status_code == 409
        def add():
            return c.post("tools/add_to_cart", json={"dish_id":"D0001"}).raise_for_status().json()
        add()
        ticket = c.post("tools/preview_order",json={}).json()["confirmation_id"]
        order = c.post("tools/place_order", json={"confirmation_id": ticket}).raise_for_status().json()["order_id"]
        cart = add()
    with server() as c:
        c.headers["Authorization"] = "Bearer " + token
        assert c.get("profile").json()["address"] == "Test block"
        fresh = c.post("login", json=creds).raise_for_status().json()["token"]
        c.headers["Authorization"] = "Bearer " + fresh
        assert c.post("tools/view_cart",json={}).json()==cart
        assert c.post("tools/track_order",json={}).json()["order_id"]==order
        assert c.post("tools/place_order",json={"confirmation_id":ticket}).status_code==400
    print("Restart passed: account, session, profile, cart, order and replay rejection")


if __name__ == "__main__":
    check()
