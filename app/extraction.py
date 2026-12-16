"""PDF field extraction.

A `PdfReader` turns PDF bytes into an `Extraction`: for each order field, the raw value the
model read, the evidence text it copied and the page it came from. The model only reads;
`app.validators` decides whether a value is valid.

`GeminiReader` is the real reader. Tests inject a fake through `create_app(settings, reader=...)`.
"""

import logging
import time
from collections.abc import Callable
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from app.models import ORDER_FIELDS

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 60
ATTEMPTS = 2  # total, including the first call
RETRY_DELAY_SECONDS = 1.0


class ExtractionError(Exception):
    """The model could not produce an extraction. `status_code` is the API response code."""

    status_code = 502
    detail = "The extraction model returned an invalid response"


class ExtractionUnavailable(ExtractionError):
    status_code = 503
    detail = "The extraction service is unavailable, try again later"


class ExtractionTimeout(ExtractionError):
    status_code = 504
    detail = "The extraction service timed out"


class ExtractedField(BaseModel):
    value: str | None = None
    evidence: str | None = None
    page: int | None = None


class Extraction(BaseModel):
    patient_first_name: ExtractedField | None = None
    patient_last_name: ExtractedField | None = None
    patient_dob: ExtractedField | None = None
    provider_name: ExtractedField | None = None
    provider_npi: ExtractedField | None = None


class PdfReader(Protocol):
    def extract(self, pdf: bytes) -> Extraction: ...


_FIELD_SCHEMA = {
    "type": ["object", "null"],
    "properties": {
        "value": {"type": ["string", "null"]},
        "evidence": {"type": ["string", "null"]},
        "page": {"type": ["integer", "null"]},
    },
    "required": ["value", "evidence", "page"],
}

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {field: _FIELD_SCHEMA for field in ORDER_FIELDS},
    "required": list(ORDER_FIELDS),
}

PROMPT = """\
You read a durable medical equipment (DME) order. It may be scanned, faxed or several pages long.

Extract these fields:
- patient_first_name, patient_last_name: the patient's name.
- patient_dob: the patient's date of birth.
- provider_name: the ORDERING provider's name (the one who orders or signs for the equipment).
  Never use the referring provider, the primary care provider or the supplier.
- provider_npi: the ordering provider's NPI. Never another provider's NPI.

For each field return:
- value: the text exactly as written in the document. Copy it character for character. Do not
  reformat, correct, complete or translate it.
- evidence: the short line or phrase of the document where you read the value, copied exactly.
- page: the 1-based page number where the value appears.

If a field is absent, unreadable, unclear, or the document gives conflicting values, set value,
evidence and page to null. Never guess, infer or make up a value.
"""


def _timeout_types() -> tuple[type[BaseException], ...]:
    types: list[type[BaseException]] = [TimeoutError]
    for module in ("httpx", "httpx2"):
        try:
            types.append(__import__(module).TimeoutException)
        except (ImportError, AttributeError):
            continue
    return tuple(types)


TIMEOUT_ERRORS = _timeout_types()


def _retryable(code: int | None) -> bool:
    return code == 429 or (code is not None and 500 <= code < 600)


class GeminiReader:
    """Sends the PDF bytes to Gemini with a JSON schema and parses the reply.

    One call has a 60 s client timeout. A 429 or 5xx is retried once (2 attempts in all),
    then raises `ExtractionUnavailable`. A timeout raises `ExtractionTimeout`. Any other
    API error, or a reply that doesn't match the schema, raises `ExtractionError`.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        client: Any = None,
        attempts: int = ATTEMPTS,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.model = model
        self.attempts = attempts
        self.sleep = sleep
        self.client = client if client is not None else self._make_client(api_key)

    @staticmethod
    def _make_client(api_key: str) -> Any:
        from google import genai
        from google.genai import types

        http_options = types.HttpOptions(
            timeout=TIMEOUT_SECONDS * 1000,  # milliseconds
            retry_options=types.HttpRetryOptions(attempts=1),  # retries are done here
        )
        return genai.Client(api_key=api_key, http_options=http_options)

    def _config(self) -> Any:
        from google.genai import types

        return types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
            response_json_schema=RESPONSE_SCHEMA,
        )

    def _contents(self, pdf: bytes) -> list:
        from google.genai import types

        return [types.Part.from_bytes(data=pdf, mime_type="application/pdf"), PROMPT]

    def _call(self, pdf: bytes) -> Any:
        from google.genai import errors

        for attempt in range(1, self.attempts + 1):
            try:
                return self.client.models.generate_content(
                    model=self.model, contents=self._contents(pdf), config=self._config()
                )
            except TIMEOUT_ERRORS:
                logger.warning("Extraction timed out (attempt %d)", attempt)
                raise ExtractionTimeout from None
            except errors.APIError as exc:
                code = getattr(exc, "code", None)
                logger.warning("Extraction API error %s (attempt %d)", code, attempt)
                if not _retryable(code):
                    raise ExtractionError from None
                if attempt == self.attempts:
                    raise ExtractionUnavailable from None
                self.sleep(RETRY_DELAY_SECONDS)
            except Exception as exc:
                logger.warning("Extraction call failed: %s", type(exc).__name__)
                raise ExtractionUnavailable from None
        raise ExtractionUnavailable  # attempts < 1

    def extract(self, pdf: bytes) -> Extraction:
        response = self._call(pdf)
        try:
            text = response.text
        except Exception:  # a blocked or empty reply can raise instead of returning None
            text = None
        if not text:
            logger.warning("Extraction returned no text")
            raise ExtractionError
        try:
            return Extraction.model_validate_json(text)
        except ValidationError:
            logger.warning("Extraction reply did not match the schema")
            raise ExtractionError from None
