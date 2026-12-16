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


# --- Token edge cases (review fixes) ---

SECRET = "test-secret-not-for-production-0123456789"  # the `settings` fixture's secret


def _get_orders(client, token: str):
    return client.get("/orders", headers={"Authorization": f"Bearer {token}"})


def _user_id(client, email: str) -> int:
    from sqlmodel import Session, select

    from app.models import User

    with Session(client.app.state.engine) as s:
        return s.exec(select(User).where(User.email == email)).one().id


def test_expired_token_is_401(client):
    import jwt

    register_and_login(client, "exp@example.com")
    uid = _user_id(client, "exp@example.com")
    token = jwt.encode({"sub": str(uid), "exp": 1}, SECRET, algorithm="HS256")
    assert _get_orders(client, token).status_code == 401


def test_token_without_exp_is_401(client):
    import jwt

    register_and_login(client, "noexp@example.com")
    uid = _user_id(client, "noexp@example.com")
    token = jwt.encode({"sub": str(uid)}, SECRET, algorithm="HS256")
    assert _get_orders(client, token).status_code == 401


def test_unsigned_alg_none_token_is_401(client):
    import jwt

    register_and_login(client, "none@example.com")
    uid = _user_id(client, "none@example.com")
    token = jwt.encode({"sub": str(uid), "exp": 9999999999}, None, algorithm="none")
    assert _get_orders(client, token).status_code == 401


def test_valid_token_for_missing_user_is_401(client):
    import jwt

    token = jwt.encode({"sub": "4242", "exp": 9999999999}, SECRET, algorithm="HS256")
    assert _get_orders(client, token).status_code == 401


def test_control_valid_token_is_accepted(client):
    import jwt

    register_and_login(client, "ok@example.com")
    uid = _user_id(client, "ok@example.com")
    token = jwt.encode({"sub": str(uid), "exp": 9999999999}, SECRET, algorithm="HS256")
    assert _get_orders(client, token).status_code == 200
