"""Upload checks and turning an `Extraction` into order values plus issues."""

import io
from typing import Any

from fastapi import HTTPException, Request, UploadFile, status
from pypdf import PdfReader as PypdfReader
from pypdf.errors import PyPdfError

from app.extraction import Extraction, GeminiReader, PdfReader
from app.models import ORDER_FIELDS
from app.validators import Issue, validate_fields

MAX_UPLOAD_BYTES = 14 * 1024 * 1024  # Gemini's inline request limit
MAX_PAGES = 50
MAX_TEXT_CHARS = 500  # cap on raw_value and evidence kept in issues
CHUNK = 1024 * 1024


def get_reader(request: Request) -> PdfReader:
    """The injected reader, else a Gemini reader. A missing API key is a 503 here, per request."""
    app = request.app
    if app.state.reader is not None:
        return app.state.reader
    settings = app.state.settings
    if not settings.gemini_api_key:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "PDF extraction is not configured")
    app.state.reader = GeminiReader(settings.gemini_api_key, settings.gemini_model)
    return app.state.reader


def read_pdf(file: UploadFile) -> tuple[bytes, int]:
    """Read and check the upload. Returns the bytes and the page count.

    413 over 14 MB, 415 when it isn't a PDF, 422 when it is empty, encrypted, unreadable
    or has too many pages.
    """
    buf = bytearray()
    while chunk := file.file.read(CHUNK):
        buf.extend(chunk)
        if len(buf) > MAX_UPLOAD_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File is larger than 14 MB")
    data = bytes(buf)
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "File is empty")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "File is not a PDF")
    try:
        pdf = PypdfReader(io.BytesIO(data))
        if pdf.is_encrypted:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "PDF is encrypted or password protected"
            )
        pages = len(pdf.pages)
    except (PyPdfError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "PDF could not be read"
        ) from None
    if pages == 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "PDF has no pages")
    if pages > MAX_PAGES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"PDF has more than {MAX_PAGES} pages"
        )
    return data, pages


def _clip(text: str | None) -> str | None:
    return None if text is None else text[:MAX_TEXT_CHARS]


def to_order_values(extraction: Extraction, page_count: int) -> tuple[dict[str, Any], list[dict]]:
    """Validate the extracted values. An invalid or missing value becomes null with an issue
    that keeps the raw value, evidence and page. Never a 422: the order is saved for review.
    """
    fields = {f: getattr(extraction, f) for f in ORDER_FIELDS}
    raw = {f: (x.value if x is not None else None) for f, x in fields.items()}
    values, issues = validate_fields(raw)

    def provenance(field: str) -> tuple[str | None, int | None]:
        x = fields[field]
        if x is None:
            return None, None
        page = x.page if x.page is not None and 1 <= x.page <= page_count else None
        return _clip(x.evidence), page

    out: list[dict] = []
    for issue in issues:
        evidence, page = provenance(issue.field)
        out.append(
            Issue(
                field=issue.field,
                code=issue.code,
                raw_value=_clip(issue.raw_value),
                evidence=evidence,
                page=page,
            ).to_dict()
        )
    return values, out
