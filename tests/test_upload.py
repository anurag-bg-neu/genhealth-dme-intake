"""POST /orders/upload with a fake reader: no network, no Gemini."""

import io
import logging
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app.config import Settings
from app.extraction import (
    ExtractedField,
    Extraction,
    ExtractionError,
    ExtractionTimeout,
    ExtractionUnavailable,
    GeminiReader,
)
from app.factory import create_app
from app.upload import MAX_PAGES, MAX_TEXT_CHARS, MAX_UPLOAD_BYTES
from tests.conftest import register_and_login


def make_pdf(pages: int = 1, password: str | None = None) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    if password is not None:
        writer.encrypt(password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def field(value, evidence=None, page=1) -> ExtractedField:
    return ExtractedField(value=value, evidence=evidence or f"line with {value}", page=page)


GOOD = Extraction(
    patient_first_name=field("Jane"),
    patient_last_name=field("Doe"),
    patient_dob=field("04/02/1950"),
    provider_name=field("John Smith, MD", page=2),
    provider_npi=field("1234567893", page=2),
)


class FakeReader:
    def __init__(self, result: Extraction | Exception = GOOD) -> None:
        self.result = result
        self.calls: list[bytes] = []

    def extract(self, pdf: bytes) -> Extraction:
        self.calls.append(pdf)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def reader() -> FakeReader:
    return FakeReader()


@pytest.fixture
def up(settings, reader) -> Iterator[TestClient]:
    with TestClient(create_app(settings, reader=reader)) as c:
        yield c


@pytest.fixture
def carol(up) -> dict:
    return register_and_login(up, "carol@example.com")


def upload(client, headers, data: bytes = b"", name="order.pdf", ctype="application/pdf"):
    return client.post("/orders/upload", files={"file": (name, data, ctype)}, headers=headers)


def order_count(client, headers) -> int:
    return len(client.get("/orders", headers=headers).json())


# --- happy path ---


def test_upload_creates_complete_order(up, carol, reader):
    pdf = make_pdf(pages=2)
    r = upload(up, carol, pdf)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "complete"
    assert body["issues"] == []
    assert body["patient_first_name"] == "Jane"
    assert body["patient_dob"] == "1950-04-02"
    assert body["provider_name"] == "John Smith"
    assert body["provider_npi"] == "1234567893"
    assert reader.calls == [pdf]  # the reader gets the PDF bytes as uploaded
    assert up.get(f"/orders/{body['id']}", headers=carol).json() == body


def test_uploaded_order_is_owned_by_uploader(up, carol):
    oid = upload(up, carol, make_pdf()).json()["id"]
    dave = register_and_login(up, "dave@example.com")
    assert up.get(f"/orders/{oid}", headers=dave).status_code == 404
    assert order_count(up, dave) == 0


def test_content_type_is_not_trusted_magic_bytes_are(up, carol):
    r = upload(up, carol, make_pdf(), name="scan.bin", ctype="application/octet-stream")
    assert r.status_code == 201


# --- invalid model values: null + issue, saved, never 422 ---


def test_invalid_values_become_null_with_issues(up, carol, reader):
    reader.result = Extraction(
        patient_first_name=field("Jane"),
        patient_last_name=field("D0e!", evidence="Patient: Jane D0e!", page=1),
        patient_dob=field("2999-01-01", page=1),
        provider_name=field("John Smith"),
        provider_npi=field("1234567890", evidence="NPI 1234567890", page=2),
    )
    r = upload(up, carol, make_pdf(pages=2))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "needs_review"
    assert body["patient_last_name"] is None
    assert body["patient_dob"] is None
    assert body["provider_npi"] is None
    assert body["patient_first_name"] == "Jane"
    issues = {i["field"]: i for i in body["issues"]}
    assert issues["patient_last_name"] == {
        "field": "patient_last_name",
        "code": "invalid_format",
        "raw_value": "D0e!",
        "evidence": "Patient: Jane D0e!",
        "page": 1,
    }
    assert issues["patient_dob"]["code"] == "implausible_date"
    assert issues["provider_npi"]["code"] == "invalid_npi_checksum"
    assert issues["provider_npi"]["raw_value"] == "1234567890"
    assert issues["provider_npi"]["page"] == 2
    assert set(issues) == {"patient_last_name", "patient_dob", "provider_npi"}


def test_null_fields_become_missing_issues(up, carol, reader):
    reader.result = Extraction(
        patient_first_name=field("Jane"),
        patient_last_name=ExtractedField(),  # model said null
        provider_name=None,  # field object itself null
    )
    body = upload(up, carol, make_pdf()).json()
    assert body["status"] == "needs_review"
    codes = {i["field"]: i["code"] for i in body["issues"]}
    assert codes == {
        "patient_last_name": "missing",
        "patient_dob": "missing",
        "provider_name": "missing",
        "provider_npi": "missing",
    }
    for issue in body["issues"]:
        assert issue["raw_value"] is None


def test_out_of_range_page_is_dropped(up, carol, reader):
    reader.result = Extraction(patient_last_name=field("D0e", page=7))
    body = upload(up, carol, make_pdf(pages=2)).json()
    issue = next(i for i in body["issues"] if i["field"] == "patient_last_name")
    assert issue["page"] is None
    assert issue["evidence"] == "line with D0e"


def test_long_raw_value_and_evidence_are_clipped(up, carol, reader):
    long = "1" * 5000
    reader.result = Extraction(provider_npi=ExtractedField(value=long, evidence=long, page=1))
    body = upload(up, carol, make_pdf()).json()
    issue = next(i for i in body["issues"] if i["field"] == "provider_npi")
    assert issue["code"] == "invalid_format"
    assert len(issue["raw_value"]) == MAX_TEXT_CHARS
    assert len(issue["evidence"]) == MAX_TEXT_CHARS


def test_issues_on_uploaded_order_clear_after_patch(up, carol, reader):
    reader.result = Extraction(**{**GOOD.model_dump(), "provider_npi": field("1234567890")})
    body = upload(up, carol, make_pdf()).json()
    assert body["status"] == "needs_review"
    r = up.patch(f"/orders/{body['id']}", json={"provider_npi": "1234567893"}, headers=carol)
    assert r.json()["status"] == "complete"
    assert r.json()["issues"] == []


def test_last_comma_first_name_is_split(up, carol, reader):
    whole = field("NAKAMURA, KENJI T", evidence="Patient: NAKAMURA, KENJI T")
    reader.result = Extraction(
        **{**GOOD.model_dump(), "patient_first_name": None, "patient_last_name": whole}
    )
    body = upload(up, carol, make_pdf()).json()
    assert body["patient_first_name"] == "KENJI"
    assert body["patient_last_name"] == "NAKAMURA"
    assert body["status"] == "complete"
    assert body["issues"] == []


def test_conflicting_name_is_ambiguous_with_provenance(up, carol, reader):
    reader.result = Extraction(
        **{
            **GOOD.model_dump(),
            "patient_first_name": field("Yuki", evidence="First: Yuki", page=1),
            "patient_last_name": field("Nakamura, Kenji"),
        }
    )
    body = upload(up, carol, make_pdf()).json()
    assert body["status"] == "needs_review"
    assert body["patient_first_name"] is None
    assert body["patient_last_name"] == "Nakamura"
    assert body["issues"] == [
        {
            "field": "patient_first_name",
            "code": "ambiguous",
            "raw_value": "Yuki",
            "evidence": "First: Yuki",
            "page": 1,
        }
    ]


def test_ocr_noisy_dob_is_flagged_then_fixed_by_patch(up, carol, reader):
    noisy = field("O3/14/1961", evidence="DOB: O3/14/1961", page=1)
    reader.result = Extraction(**{**GOOD.model_dump(), "patient_dob": noisy})
    body = upload(up, carol, make_pdf()).json()
    assert body["patient_dob"] is None
    assert body["status"] == "needs_review"
    assert body["issues"] == [
        {
            "field": "patient_dob",
            "code": "ocr_suspect",
            "raw_value": "O3/14/1961",
            "evidence": "DOB: O3/14/1961",
            "page": 1,
        }
    ]
    r = up.patch(f"/orders/{body['id']}", json={"patient_dob": "03/14/1961"}, headers=carol)
    assert r.status_code == 200
    assert r.json()["patient_dob"] == "1961-03-14"
    assert r.json()["issues"] == []
    assert r.json()["status"] == "complete"


def test_patch_clears_only_edited_fields_issues(up, carol, reader):
    reader.result = Extraction(
        **{**GOOD.model_dump(), "patient_dob": field("O3/14/1961"), "provider_npi": None}
    )
    body = upload(up, carol, make_pdf()).json()
    assert {i["field"] for i in body["issues"]} == {"patient_dob", "provider_npi"}
    r = up.patch(f"/orders/{body['id']}", json={"patient_dob": "03/14/1961"}, headers=carol)
    assert [(i["field"], i["code"]) for i in r.json()["issues"]] == [("provider_npi", "missing")]
    assert r.json()["status"] == "needs_review"


def test_patch_name_split_clears_both_name_issues(up, carol, reader):
    reader.result = Extraction(
        **{**GOOD.model_dump(), "patient_first_name": None, "patient_last_name": None}
    )
    body = upload(up, carol, make_pdf()).json()
    assert {i["field"] for i in body["issues"]} == {"patient_first_name", "patient_last_name"}
    r = up.patch(
        f"/orders/{body['id']}", json={"patient_last_name": "Nakamura, Kenji"}, headers=carol
    )
    assert r.status_code == 200
    assert r.json()["issues"] == []
    assert r.json()["status"] == "complete"


def test_invalid_patch_keeps_uploaded_issues(up, carol, reader):
    reader.result = Extraction(**{**GOOD.model_dump(), "patient_dob": field("O3/14/1961")})
    body = upload(up, carol, make_pdf()).json()
    r = up.patch(f"/orders/{body['id']}", json={"patient_dob": "O3/14/1961"}, headers=carol)
    assert r.status_code == 422
    order = up.get(f"/orders/{body['id']}", headers=carol).json()
    assert order == body


# --- file checks: rejected before the model is called ---


@pytest.mark.parametrize(
    ("data", "status", "fragment"),
    [
        (b"", 422, "empty"),
        (b"hello, not a pdf", 415, "not a PDF"),
        (b"\x89PNG\r\n\x1a\n" + b"0" * 100, 415, "not a PDF"),
        (b"%PDF-1.7\nthis is not really a pdf", 422, "could not be read"),
    ],
)
def test_bad_files_rejected(up, carol, reader, data, status, fragment):
    r = upload(up, carol, data)
    assert r.status_code == status
    assert fragment in r.json()["detail"]
    assert reader.calls == []
    assert order_count(up, carol) == 0


def test_encrypted_pdf_is_422(up, carol, reader):
    r = upload(up, carol, make_pdf(password="secret"))
    assert r.status_code == 422
    assert r.json() == {
        "code": "unprocessable_content",
        "detail": "PDF is encrypted or password protected",
    }
    assert reader.calls == []


def test_pdf_with_no_pages_is_422(up, carol, reader):
    r = upload(up, carol, make_pdf(pages=0))
    assert r.status_code == 422
    assert "no pages" in r.json()["detail"]
    assert reader.calls == []


def test_too_many_pages_is_422(up, carol, reader):
    r = upload(up, carol, make_pdf(pages=MAX_PAGES + 1))
    assert r.status_code == 422
    assert reader.calls == []


def test_over_14mb_is_413(up, carol, reader):
    data = b"%PDF-1.7\n" + b"0" * MAX_UPLOAD_BYTES
    r = upload(up, carol, data)
    assert r.status_code == 413
    assert r.json()["code"] == "content_too_large"
    assert reader.calls == []
    assert order_count(up, carol) == 0


def test_missing_file_is_422(up, carol, reader):
    r = up.post("/orders/upload", headers=carol)
    assert r.status_code == 422
    assert r.json()["code"] == "validation_error"
    assert reader.calls == []


def test_upload_requires_auth(up, reader):
    assert upload(up, {}, make_pdf()).status_code == 401
    assert reader.calls == []


# --- model errors: mapped status, nothing saved ---


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (ExtractionError(), 502, "bad_gateway"),
        (ExtractionUnavailable(), 503, "service_unavailable"),
        (ExtractionTimeout(), 504, "gateway_timeout"),
    ],
)
def test_model_errors_save_nothing(up, carol, reader, error, status, code):
    reader.result = error
    r = upload(up, carol, make_pdf())
    assert r.status_code == status
    assert r.json() == {"code": code, "detail": type(error).detail}
    assert order_count(up, carol) == 0


# --- reader wiring ---


def test_missing_api_key_is_503_at_request_not_startup(client, alice):
    # `client` has no injected reader and an empty GEMINI_API_KEY: the app still boots.
    assert client.get("/health").status_code == 200
    r = upload(client, alice, make_pdf())
    assert r.status_code == 503
    assert r.json() == {"code": "service_unavailable", "detail": "PDF extraction is not configured"}
    assert order_count(client, alice) == 0


def test_api_key_builds_gemini_reader_lazily():
    settings = Settings(
        _env_file=None,
        jwt_secret="test-secret-not-for-production-0123456789",
        database_url="sqlite://",
        gemini_api_key="fake-key-for-tests",
    )
    app = create_app(settings)
    assert app.state.reader is None  # nothing built at startup

    from app.upload import get_reader

    class Req:
        pass

    req = Req()
    req.app = app
    built = get_reader(req)
    assert isinstance(built, GeminiReader)
    assert built.model == settings.gemini_model
    assert get_reader(req) is built  # reused across requests


# --- logging ---


def test_upload_logs_no_patient_data(up, carol, reader, caplog):
    reader.result = Extraction(
        **{**GOOD.model_dump(), "provider_npi": field("1234567890", evidence="NPI: 1234567890")}
    )
    with caplog.at_level(logging.DEBUG):
        body = upload(up, carol, make_pdf()).json()
    text = caplog.text
    assert str(body["id"]) in text
    assert "invalid_npi_checksum" in text
    for phi in ("Jane", "Doe", "1950", "04/02", "Smith", "1234567890", "NPI:"):
        assert phi not in text


# --- body size is checked before the body is read (review fix) ---


def test_oversized_body_is_413_before_auth(up, reader):
    data = b"%PDF-1.7\n" + b"0" * (MAX_UPLOAD_BYTES + 128 * 1024)
    r = upload(up, {}, data)  # no token: the size check comes first, nothing is spooled
    assert r.status_code == 413
    assert r.json()["code"] == "content_too_large"
    assert reader.calls == []


def test_upload_without_content_length_is_411(up, carol, reader):
    def body() -> Iterator[bytes]:
        yield b'--x\r\nContent-Disposition: form-data; name="file"; filename="o.pdf"\r\n\r\n'
        yield make_pdf()
        yield b"\r\n--x--\r\n"

    r = up.post(
        "/orders/upload",
        content=body(),
        headers={**carol, "Content-Type": "multipart/form-data; boundary=x"},
    )
    assert r.status_code == 411
    assert r.json()["code"] == "length_required"
    assert reader.calls == []
    assert order_count(up, carol) == 0


def test_bad_content_length_is_400(up, carol, reader):
    r = up.post(
        "/orders/upload",
        content=b"x",
        headers={
            **carol,
            "Content-Type": "multipart/form-data; boundary=x",
            "Content-Length": "-5",
        },
    )
    assert r.status_code == 400
    assert reader.calls == []
