"""Deterministic checks for the 5 order fields.

Each validator returns `(value, None)` when the value is valid (normalized), or
`(None, IssueCode)` when it is missing or invalid. Nothing is guessed: a value
that can't be read unambiguously is rejected, never repaired.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Any, NamedTuple


class IssueCode(StrEnum):
    missing = "missing"
    invalid_format = "invalid_format"
    invalid_npi_checksum = "invalid_npi_checksum"
    implausible_date = "implausible_date"
    ambiguous = "ambiguous"


ISSUE_MESSAGES = {
    IssueCode.missing: "Value is missing",
    IssueCode.invalid_format: "Value has an invalid format",
    IssueCode.invalid_npi_checksum: "NPI check digit is invalid",
    IssueCode.implausible_date: "Date is in the future or more than 120 years ago",
    IssueCode.ambiguous: "Conflicting values in the document",
}


class Result(NamedTuple):
    value: Any
    issue: IssueCode | None


@dataclass(frozen=True)
class Issue:
    field: str
    code: IssueCode
    raw_value: str | None = None
    evidence: str | None = None
    page: int | None = None

    def to_dict(self) -> dict:
        return {**asdict(self), "code": str(self.code)}


def _blank(raw: object) -> bool:
    return raw is None or (isinstance(raw, str) and not raw.strip())


# --- NPI ---

NPI_PREFIX_SUM = 24  # Luhn contribution of the "80840" prefix (CMS NPI standard)


def _npi_check_digit(first9: str) -> int:
    total = NPI_PREFIX_SUM
    for i, ch in enumerate(reversed(first9)):
        d = int(ch)
        if i % 2 == 0:  # double every other digit, starting from the rightmost
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return (10 - total % 10) % 10


def validate_npi(raw: object) -> Result:
    if _blank(raw):
        return Result(None, IssueCode.missing)
    npi = re.sub(r"[\s-]", "", str(raw))  # separators only, no other repair
    if not re.fullmatch(r"\d{10}", npi):
        return Result(None, IssueCode.invalid_format)
    if _npi_check_digit(npi[:9]) != int(npi[9]):
        return Result(None, IssueCode.invalid_npi_checksum)
    return Result(npi, None)


# --- DOB ---

# Month-first only (US documents). Day-first and two-digit years are rejected, not guessed.
DOB_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y%m%d",
    "%m/%d/%Y",
    "%m-%d-%Y",
    "%m.%d.%Y",
    "%B %d %Y",
    "%b %d %Y",
    "%d %B %Y",
    "%d %b %Y",
    "%d-%b-%Y",
    "%d-%B-%Y",
)
MAX_AGE_YEARS = 120


def _parse_date(text: str) -> date | None:
    text = re.sub(r"(?<=[A-Za-z])\.", "", text)  # "Apr." -> "Apr"
    text = " ".join(text.replace(",", " ").split())
    for fmt in DOB_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _age(dob: date, today: date) -> int:
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def validate_dob(raw: object, today: date | None = None) -> Result:
    if _blank(raw):
        return Result(None, IssueCode.missing)
    today = today or date.today()
    if isinstance(raw, datetime):
        dob = raw.date()
    elif isinstance(raw, date):
        dob = raw
    else:
        dob = _parse_date(str(raw).strip())
        if dob is None:
            return Result(None, IssueCode.invalid_format)
    if dob > today or _age(dob, today) > MAX_AGE_YEARS:
        return Result(None, IssueCode.implausible_date)
    return Result(dob, None)


# --- Names ---

PATIENT_NAME_MAX = 100
PROVIDER_NAME_MAX = 200
NAME_PUNCTUATION = " '-.’"

CREDENTIALS = frozenset(
    {
        "MD", "DO", "DPM", "NP", "PA", "PAC", "RN", "APRN", "FNP", "FNPC", "FNPBC", "DNP",
        "CRNP", "CNP", "ANP", "ACNP", "PHD", "DDS", "DMD", "OD", "DC", "PT", "DPT", "OT",
        "OTR", "MBBS", "FACS", "FACP", "FAAOS", "FACC", "MPH", "MS", "MSN", "BSN", "RPH",
        "PHARMD", "CPO", "CO", "LPN",
    }
)  # fmt: skip


def _is_credential(token: str) -> bool:
    return re.sub(r"[.\-]", "", token).upper() in CREDENTIALS


def _strip_credentials(name: str) -> str:
    """Drop trailing credentials: "John Smith, MD" / "Jane Roe D.P.M." -> the name.

    After a comma, a part is dropped only if every token in it is a credential, so
    "Smith, John" is kept. Without a comma, a trailing credential is dropped only
    while at least 2 tokens remain, so the surname in "John Do" is kept.
    """
    parts = [p.strip() for p in name.split(",")]
    while len(parts) > 1 and all(_is_credential(t) for t in parts[-1].split()):
        parts.pop()
    if len(parts) > 1:
        return ", ".join(parts)
    tokens = parts[0].split()
    while len(tokens) > 2 and _is_credential(tokens[-1]):
        tokens.pop()
    return " ".join(tokens)


def _check_name(name: str, max_len: int, extra_chars: str = "") -> Result:
    allowed = NAME_PUNCTUATION + extra_chars
    if (
        len(name) > max_len
        or not any(c.isalpha() for c in name)
        or not all(c.isalpha() or c in allowed for c in name)
    ):
        return Result(None, IssueCode.invalid_format)
    return Result(name, None)


def validate_patient_name(raw: object) -> Result:
    if _blank(raw):
        return Result(None, IssueCode.missing)
    return _check_name(" ".join(str(raw).split()), PATIENT_NAME_MAX)


def validate_provider_name(raw: object) -> Result:
    if _blank(raw):
        return Result(None, IssueCode.missing)
    name = _strip_credentials(" ".join(str(raw).split()))
    if not name or all(_is_credential(t) for t in name.replace(",", " ").split()):
        return Result(None, IssueCode.invalid_format)
    return _check_name(name, PROVIDER_NAME_MAX, extra_chars=",")


# --- Whole order ---

VALIDATORS: dict[str, Callable[..., Result]] = {
    "patient_first_name": validate_patient_name,
    "patient_last_name": validate_patient_name,
    "patient_dob": validate_dob,
    "provider_name": validate_provider_name,
    "provider_npi": validate_npi,
}


def validate_fields(
    raw: Mapping[str, object], today: date | None = None
) -> tuple[dict[str, Any], list[Issue]]:
    """Validate the order fields present in `raw`.

    Returns the values to store (None for anything missing or invalid) and one
    issue per such field, keeping the raw value for a reviewer.
    """
    values: dict[str, Any] = {}
    issues: list[Issue] = []
    for field, raw_value in raw.items():
        validator = VALIDATORS.get(field)
        if validator is None:
            continue
        if field == "patient_dob":
            result = validator(raw_value, today=today)
        else:
            result = validator(raw_value)
        values[field] = result.value
        if result.issue is not None:
            raw_text = None if raw_value is None else str(raw_value)
            issues.append(Issue(field=field, code=result.issue, raw_value=raw_text))
    return values, issues
