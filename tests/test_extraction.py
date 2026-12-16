"""GeminiReader with a fake genai client: retry, timeout and parsing, no network."""

import json

import httpx2 as httpx
import pytest
from google.genai import errors

from app.extraction import (
    PROMPT,
    RESPONSE_SCHEMA,
    TIMEOUT_SECONDS,
    ExtractionError,
    ExtractionTimeout,
    ExtractionUnavailable,
    GeminiReader,
)
from app.models import ORDER_FIELDS

GOOD_JSON = json.dumps(
    {
        "patient_first_name": {"value": "Jane", "evidence": "Patient: Jane Doe", "page": 1},
        "patient_last_name": {"value": "Doe", "evidence": "Patient: Jane Doe", "page": 1},
        "patient_dob": {"value": "04/02/1950", "evidence": "DOB 04/02/1950", "page": 1},
        "provider_name": {"value": "John Smith, MD", "evidence": "Ordering: John Smith", "page": 2},
        "provider_npi": None,
    }
)


class Response:
    def __init__(self, text):
        self._text = text

    @property
    def text(self):
        if isinstance(self._text, Exception):
            raise self._text
        return self._text


class FakeModels:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def generate_content(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome if isinstance(outcome, Response) else Response(outcome)


class FakeClient:
    def __init__(self, *outcomes):
        self.models = FakeModels(outcomes)


def api_error(code: int) -> errors.APIError:
    cls = errors.ClientError if code < 500 else errors.ServerError
    return cls(code, {"error": {"code": code, "message": "x", "status": "X"}})


def make_reader(*outcomes):
    sleeps: list[float] = []
    client = FakeClient(*outcomes)
    reader = GeminiReader("k", "test-model", client=client, sleep=sleeps.append)
    return reader, client.models, sleeps


def test_parses_structured_reply():
    reader, models, sleeps = make_reader(GOOD_JSON)
    out = reader.extract(b"%PDF-1.7 bytes")
    assert out.patient_first_name.value == "Jane"
    assert out.provider_name.page == 2
    assert out.provider_npi is None
    assert len(models.calls) == 1
    assert sleeps == []


def test_sends_pdf_bytes_prompt_and_schema():
    reader, models, _ = make_reader(GOOD_JSON)
    reader.extract(b"%PDF-1.7 bytes")
    call = models.calls[0]
    assert call["model"] == "test-model"
    part, prompt = call["contents"]
    assert part.inline_data.data == b"%PDF-1.7 bytes"
    assert part.inline_data.mime_type == "application/pdf"
    assert prompt == PROMPT
    assert call["config"].response_mime_type == "application/json"
    assert call["config"].response_json_schema == RESPONSE_SCHEMA
    assert call["config"].temperature == 0


def test_schema_has_value_evidence_page_per_field_all_nullable():
    assert set(RESPONSE_SCHEMA["properties"]) == set(ORDER_FIELDS)
    for schema in RESPONSE_SCHEMA["properties"].values():
        assert "null" in schema["type"]
        assert set(schema["required"]) == {"value", "evidence", "page"}
        for prop in schema["properties"].values():
            assert "null" in prop["type"]


def test_prompt_rules():
    text = PROMPT.lower()
    assert "ordering" in text and "referring" in text
    assert "exactly" in text
    assert "null" in text and "never guess" in text


@pytest.mark.parametrize("code", [429, 500, 503])
def test_retries_once_then_succeeds(code):
    reader, models, sleeps = make_reader(api_error(code), GOOD_JSON)
    assert reader.extract(b"pdf").patient_last_name.value == "Doe"
    assert len(models.calls) == 2
    assert len(sleeps) == 1


@pytest.mark.parametrize("code", [429, 500, 503])
def test_two_failed_attempts_is_unavailable(code):
    reader, models, _ = make_reader(api_error(code), api_error(code), GOOD_JSON)
    with pytest.raises(ExtractionUnavailable):
        reader.extract(b"pdf")
    assert len(models.calls) == 2  # 2 attempts total, never a third


@pytest.mark.parametrize("code", [400, 403, 404])
def test_other_client_errors_are_bad_gateway_without_retry(code):
    reader, models, _ = make_reader(api_error(code), GOOD_JSON)
    with pytest.raises(ExtractionError) as info:
        reader.extract(b"pdf")
    assert type(info.value) is ExtractionError
    assert info.value.status_code == 502
    assert len(models.calls) == 1


@pytest.mark.parametrize("exc", [httpx.ReadTimeout("t"), httpx.ConnectTimeout("t"), TimeoutError()])
def test_timeout_is_gateway_timeout(exc):
    reader, models, _ = make_reader(exc, GOOD_JSON)
    with pytest.raises(ExtractionTimeout) as info:
        reader.extract(b"pdf")
    assert info.value.status_code == 504
    assert len(models.calls) == 1


def test_connection_error_is_unavailable():
    reader, _, _ = make_reader(httpx.ConnectError("refused"))
    with pytest.raises(ExtractionUnavailable) as info:
        reader.extract(b"pdf")
    assert info.value.status_code == 503


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "not json",
        json.dumps({"patient_dob": {"value": 5, "evidence": None, "page": "x"}}),
        json.dumps([1, 2]),
        Response(ValueError("blocked")),  # .text raises on a blocked reply
    ],
)
def test_bad_reply_is_bad_gateway(text):
    reader, _, _ = make_reader(text)
    with pytest.raises(ExtractionError) as info:
        reader.extract(b"pdf")
    assert info.value.status_code == 502


def test_real_client_has_60s_timeout_and_no_sdk_retries():
    reader = GeminiReader("fake-key-for-tests", "test-model")  # builds the client, no call
    options = reader.client._api_client._http_options
    assert options.timeout == TIMEOUT_SECONDS * 1000
    assert options.retry_options.attempts == 1
