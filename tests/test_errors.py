"""Server errors: a database failure must not leak patient data into logs or the response."""

import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.factory import create_app
from tests.conftest import register_and_login
from tests.test_upload import GOOD, FakeReader, make_pdf

PHI_ORDER = {
    "patient_first_name": "Zelda",
    "patient_last_name": "Quixote",
    "patient_dob": "1950-04-02",
    "provider_name": "Hermione Granger",
    "provider_npi": "1234567893",
}
PHI = ("Zelda", "Quixote", "1950-04-02", "Hermione", "1234567893")


def _break_orders_table(client: TestClient) -> None:
    with client.app.state.engine.begin() as conn:
        conn.execute(text('DROP TABLE "order"'))


def test_db_error_message_hides_patient_data(settings):
    with TestClient(create_app(settings)) as c:  # server exceptions are raised here
        headers = register_and_login(c, "eve@example.com")
        _break_orders_table(c)
        with pytest.raises(Exception) as exc_info:
            c.post("/orders", json=PHI_ORDER, headers=headers)
    message = str(exc_info.value)
    assert "order" in message.lower()  # it is the real database error
    for value in PHI:
        assert value not in message


def test_db_error_is_500_with_code_and_no_patient_data(settings, caplog):
    with TestClient(create_app(settings), raise_server_exceptions=False) as c:
        headers = register_and_login(c, "eve@example.com")
        _break_orders_table(c)
        with caplog.at_level(logging.DEBUG):
            r = c.post("/orders", json=PHI_ORDER, headers=headers)
    assert r.status_code == 500
    assert r.json() == {"code": "internal_server_error", "detail": "Internal server error"}
    for value in PHI:
        assert value not in caplog.text
        assert value not in r.text


def test_upload_db_error_is_500_with_code(settings, caplog):
    reader = FakeReader(GOOD)
    with TestClient(create_app(settings, reader=reader), raise_server_exceptions=False) as c:
        headers = register_and_login(c, "eve@example.com")
        _break_orders_table(c)
        with caplog.at_level(logging.DEBUG):
            r = c.post(
                "/orders/upload",
                files={"file": ("o.pdf", make_pdf(), "application/pdf")},
                headers=headers,
            )
    assert r.status_code == 500
    assert r.json()["code"] == "internal_server_error"
    for value in ("Jane", "Doe", "04/02/1950", "1950-04-02", "John Smith", "1234567893"):
        assert value not in caplog.text
        assert value not in r.text
