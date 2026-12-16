from tests.conftest import register_and_login


def test_register_and_login(client):
    headers = register_and_login(client, "Carol@Example.com")
    assert headers["Authorization"].startswith("Bearer ")


def test_register_duplicate_email_is_409(client):
    register_and_login(client, "dup@example.com")
    r = client.post("/auth/register", json={"email": "DUP@example.com", "password": "another-pass"})
    assert r.status_code == 409
    assert r.json()["code"] == "conflict"


def test_register_rejects_short_password(client):
    r = client.post("/auth/register", json={"email": "x@example.com", "password": "short"})
    assert r.status_code == 422
    assert r.json()["code"] == "validation_error"
    assert "short" not in r.text  # input values are not echoed back


def test_login_wrong_password_is_401(client):
    register_and_login(client, "dave@example.com")
    r = client.post("/auth/token", data={"username": "dave@example.com", "password": "wrong-pass"})
    assert r.status_code == 401


def test_orders_require_token(client):
    assert client.get("/orders").status_code == 401


def test_bad_token_is_401(client):
    r = client.get("/orders", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401
    assert r.json() == {"code": "unauthorized", "detail": "Invalid or expired token"}


def test_token_signed_with_other_secret_is_401(client):
    import jwt

    forged = jwt.encode({"sub": "1", "exp": 9999999999}, "other-secret-xxxxxxxxxxxxxxxxxxxxxx")
    r = client.get("/orders", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401
