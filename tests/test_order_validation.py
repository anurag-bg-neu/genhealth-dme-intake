"""POST and PATCH run the same validators. Invalid input is a 422 and nothing is saved."""

GOOD = {
    "patient_first_name": " Jane ",
    "patient_last_name": "Doe",
    "patient_dob": "04/02/1950",
    "provider_name": "John Smith, MD",
    "provider_npi": "1234567893",
}


def _issue_codes(response) -> dict:
    return {e["loc"][-1]: e["code"] for e in response.json()["detail"]}


def test_post_normalizes_valid_values(client, alice):
    r = client.post("/orders", json=GOOD, headers=alice)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["patient_first_name"] == "Jane"
    assert body["patient_dob"] == "1950-04-02"
    assert body["provider_name"] == "John Smith"
    assert body["status"] == "complete"
    assert body["issues"] == []


def test_post_bad_npi_checksum_is_422(client, alice):
    r = client.post("/orders", json={**GOOD, "provider_npi": "9182734556"}, headers=alice)
    assert r.status_code == 422
    assert r.json()["code"] == "validation_error"
    assert _issue_codes(r) == {"provider_npi": "invalid_npi_checksum"}
    assert "9182734556" not in r.text  # input is not echoed back
    assert client.get("/orders", headers=alice).json() == []


def test_post_reports_every_invalid_field(client, alice):
    bad = {
        **GOOD,
        "patient_first_name": "J0hn",
        "patient_dob": "2999-01-01",
        "provider_npi": "12345",
    }
    r = client.post("/orders", json=bad, headers=alice)
    assert r.status_code == 422
    assert _issue_codes(r) == {
        "patient_first_name": "invalid_format",
        "patient_dob": "implausible_date",
        "provider_npi": "invalid_format",
    }


def test_post_day_first_dob_is_422(client, alice):
    r = client.post("/orders", json={**GOOD, "patient_dob": "25/12/1950"}, headers=alice)
    assert r.status_code == 422
    assert _issue_codes(r) == {"patient_dob": "invalid_format"}


def test_post_missing_fields_still_allowed(client, alice):
    r = client.post("/orders", json={"patient_first_name": "Jane"}, headers=alice)
    assert r.status_code == 201
    assert r.json()["status"] == "needs_review"


def test_patch_validates_and_completes(client, alice):
    oid = client.post("/orders", json={"patient_first_name": "Jane"}, headers=alice).json()["id"]
    r = client.patch(f"/orders/{oid}", json=GOOD, headers=alice)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "complete"
    assert r.json()["provider_name"] == "John Smith"


def test_patch_invalid_is_422_and_order_unchanged(client, alice):
    oid = client.post("/orders", json=GOOD, headers=alice).json()["id"]
    r = client.patch(f"/orders/{oid}", json={"provider_npi": "9182734556"}, headers=alice)
    assert r.status_code == 422
    assert _issue_codes(r) == {"provider_npi": "invalid_npi_checksum"}
    order = client.get(f"/orders/{oid}", headers=alice).json()
    assert order["provider_npi"] == "1234567893"
    assert order["status"] == "complete"


def test_patch_null_makes_order_need_review(client, alice):
    oid = client.post("/orders", json=GOOD, headers=alice).json()["id"]
    r = client.patch(f"/orders/{oid}", json={"provider_npi": None}, headers=alice)
    assert r.status_code == 200
    assert r.json()["provider_npi"] is None
    assert r.json()["status"] == "needs_review"


# --- names, OCR dates and PATCH re-checks through the API ---


def test_post_splits_last_comma_first(client, alice):
    body = {**GOOD, "patient_first_name": None, "patient_last_name": "PATEL, RAVI K"}
    r = client.post("/orders", json=body, headers=alice)
    assert r.status_code == 201, r.text
    assert r.json()["patient_first_name"] == "RAVI"
    assert r.json()["patient_last_name"] == "PATEL"
    assert r.json()["status"] == "complete"


def test_post_conflicting_names_is_422(client, alice):
    body = {**GOOD, "patient_first_name": "Asha", "patient_last_name": "Patel, Ravi"}
    r = client.post("/orders", json=body, headers=alice)
    assert r.status_code == 422
    assert _issue_codes(r) == {"patient_first_name": "ambiguous"}
    assert "Asha" not in r.text and "Ravi" not in r.text
    assert client.get("/orders", headers=alice).json() == []


def test_post_ocr_noisy_dob_is_422(client, alice):
    r = client.post("/orders", json={**GOOD, "patient_dob": "O3/14/1961"}, headers=alice)
    assert r.status_code == 422
    assert _issue_codes(r) == {"patient_dob": "ocr_suspect"}
    assert "O3/14/1961" not in r.text


def test_patch_one_name_as_last_comma_first_sets_both(client, alice):
    oid = client.post("/orders", json=GOOD, headers=alice).json()["id"]
    r = client.patch(f"/orders/{oid}", json={"patient_last_name": "Patel, Ravi"}, headers=alice)
    assert r.status_code == 200, r.text
    assert (r.json()["patient_first_name"], r.json()["patient_last_name"]) == ("Ravi", "Patel")
    assert r.json()["status"] == "complete"


def test_patch_ocr_noisy_dob_is_422_and_order_unchanged(client, alice):
    oid = client.post("/orders", json=GOOD, headers=alice).json()["id"]
    r = client.patch(f"/orders/{oid}", json={"patient_dob": "O3/14/1961"}, headers=alice)
    assert r.status_code == 422
    order = client.get(f"/orders/{oid}", headers=alice).json()
    assert order["patient_dob"] == "1950-04-02"
    assert order["status"] == "complete"


def test_patch_normalizes_edited_value(client, alice):
    oid = client.post("/orders", json=GOOD, headers=alice).json()["id"]
    r = client.patch(f"/orders/{oid}", json={"patient_dob": "03 / 14 / 1961"}, headers=alice)
    assert r.status_code == 200
    assert r.json()["patient_dob"] == "1961-03-14"
    assert r.json()["status"] == "complete"
