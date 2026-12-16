FULL = {
    "patient_first_name": "Jane",
    "patient_last_name": "Doe",
    "patient_dob": "1950-04-02",
    "provider_name": "Dr. Smith",
    "provider_npi": "1234567893",
}


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_create_full_order_is_complete(client, alice):
    r = client.post("/orders", json=FULL, headers=alice)
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "complete"
    assert body["issues"] == []
    assert body["patient_dob"] == "1950-04-02"
    assert "owner_id" not in body


def test_create_partial_order_needs_review(client, alice):
    r = client.post("/orders", json={"patient_first_name": "Jane"}, headers=alice)
    assert r.json()["status"] == "needs_review"


def test_client_cannot_set_status_issues_or_owner_on_create(client, alice, bob):
    bob_id = _user_id(client, "bob@example.com")
    payload = {
        **FULL,
        "status": "needs_review",
        "issues": [{"field": "x", "code": "y"}],
        "owner_id": bob_id,
        "id": 999,
    }
    body = client.post("/orders", json=payload, headers=alice).json()
    assert body["status"] == "complete"
    assert body["issues"] == []
    assert body["id"] != 999
    assert client.get(f"/orders/{body['id']}", headers=alice).status_code == 200
    assert client.get(f"/orders/{body['id']}", headers=bob).status_code == 404


def test_client_cannot_set_status_issues_or_owner_on_patch(client, alice, bob):
    bob_id = _user_id(client, "bob@example.com")
    oid = client.post("/orders", json={"patient_first_name": "Jane"}, headers=alice).json()["id"]
    r = client.patch(
        f"/orders/{oid}",
        json={"status": "complete", "issues": [], "owner_id": bob_id, "id": oid + 100},
        headers=alice,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == oid
    assert body["status"] == "needs_review"
    assert client.get(f"/orders/{oid}", headers=alice).status_code == 200
    assert client.get(f"/orders/{oid}", headers=bob).status_code == 404


def _user_id(client, email: str) -> int:
    from sqlmodel import Session, select

    from app.models import User

    with Session(client.app.state.engine) as s:
        return s.exec(select(User).where(User.email == email)).one().id


def test_get_list_patch_delete(client, alice):
    oid = client.post("/orders", json={"patient_first_name": "Jane"}, headers=alice).json()["id"]

    assert client.get(f"/orders/{oid}", headers=alice).json()["id"] == oid
    assert [o["id"] for o in client.get("/orders", headers=alice).json()] == [oid]

    r = client.patch(f"/orders/{oid}", json=FULL, headers=alice)
    assert r.status_code == 200
    assert r.json()["status"] == "complete"

    assert client.delete(f"/orders/{oid}", headers=alice).status_code == 204
    assert client.get(f"/orders/{oid}", headers=alice).status_code == 404


def test_list_pagination(client, alice):
    for _ in range(3):
        client.post("/orders", json={}, headers=alice)
    assert len(client.get("/orders?limit=2", headers=alice).json()) == 2
    assert len(client.get("/orders?limit=2&offset=2", headers=alice).json()) == 1


def test_other_users_order_is_404(client, alice, bob):
    oid = client.post("/orders", json=FULL, headers=alice).json()["id"]

    for method in ("get", "patch", "delete"):
        kwargs = {"json": {"patient_first_name": "X"}} if method == "patch" else {}
        r = getattr(client, method)(f"/orders/{oid}", headers=bob, **kwargs)
        assert r.status_code == 404, method
        assert r.json()["code"] == "not_found"

    assert client.get("/orders", headers=bob).json() == []
    # Alice's order is untouched.
    assert client.get(f"/orders/{oid}", headers=alice).json()["patient_first_name"] == "Jane"


def test_missing_order_is_404(client, alice):
    assert client.get("/orders/999", headers=alice).status_code == 404


def test_upload_requires_auth(client):
    assert client.post("/orders/upload").status_code == 401


# --- status filter ---


def _make(client, headers, n_complete: int, n_review: int) -> tuple[list[int], list[int]]:
    done = [
        client.post("/orders", json=FULL, headers=headers).json()["id"] for _ in range(n_complete)
    ]
    todo = [client.post("/orders", json={}, headers=headers).json()["id"] for _ in range(n_review)]
    return done, todo


def test_list_filters_by_status(client, alice):
    done, todo = _make(client, alice, 2, 3)
    got = client.get("/orders?status=complete", headers=alice).json()
    assert sorted(o["id"] for o in got) == sorted(done)
    assert {o["status"] for o in got} == {"complete"}
    got = client.get("/orders?status=needs_review", headers=alice).json()
    assert sorted(o["id"] for o in got) == sorted(todo)
    assert len(client.get("/orders", headers=alice).json()) == 5


def test_status_filter_with_pagination(client, alice):
    _make(client, alice, 1, 3)
    assert len(client.get("/orders?status=needs_review&limit=2", headers=alice).json()) == 2
    page2 = client.get("/orders?status=needs_review&limit=2&offset=2", headers=alice).json()
    assert len(page2) == 1


def test_status_filter_is_owner_scoped(client, alice, bob):
    _make(client, alice, 1, 1)
    assert client.get("/orders?status=complete", headers=bob).json() == []
    assert client.get("/orders?status=needs_review", headers=bob).json() == []


def test_unknown_status_filter_is_422(client, alice):
    r = client.get("/orders?status=done", headers=alice)
    assert r.status_code == 422
    assert r.json()["code"] == "validation_error"


def test_patch_moves_order_between_status_filters(client, alice):
    oid = client.post("/orders", json={"patient_first_name": "Jane"}, headers=alice).json()["id"]
    assert [o["id"] for o in client.get("/orders?status=needs_review", headers=alice).json()] == [
        oid
    ]
    client.patch(f"/orders/{oid}", json=FULL, headers=alice)
    assert client.get("/orders?status=needs_review", headers=alice).json() == []
    assert [o["id"] for o in client.get("/orders?status=complete", headers=alice).json()] == [oid]
