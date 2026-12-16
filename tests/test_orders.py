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


def test_client_cannot_set_status_or_issues(client, alice):
    payload = {"status": "complete", "issues": [{"field": "x", "code": "y"}], "owner_id": 99}
    body = client.post("/orders", json=payload, headers=alice).json()
    assert body["status"] == "needs_review"
    assert body["issues"] == []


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


def test_upload_is_501(client, alice):
    r = client.post("/orders/upload", headers=alice)
    assert r.status_code == 501
    assert r.json()["code"] == "not_implemented"


def test_upload_requires_auth(client):
    assert client.post("/orders/upload").status_code == 401
