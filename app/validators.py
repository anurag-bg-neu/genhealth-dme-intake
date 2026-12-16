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
    ocr_suspect = "ocr_suspect"


ISSUE_MESSAGES = {
    IssueCode.missing: "Value is missing",
    IssueCode.invalid_format: "Value has an invalid format",
    IssueCode.invalid_npi_checksum: "NPI check digit is invalid",
    IssueCode.implausible_date: "Date is in the future or more than 120 years ago",
    IssueCode.ambiguous: "Conflicting values in the document",
    IssueCode.ocr_suspect: "Letters where digits are expected (likely a scan error), not corrected",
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
    if not re.fullmatch(r"[0-9]{10}", npi):  # ASCII only: \d also matches other scripts' digits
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


# Letters a scan commonly produces in place of digits (O for 0, l or I for 1).
OCR_DIGIT_LOOKALIKES = "OoQDIl|"
_DIGITISH = rf"[\d{re.escape(OCR_DIGIT_LOOKALIKES)}]"
_NUMERIC_DATE_SHAPE = re.compile(
    rf"{_DIGITISH}{{1,2}}([/.-]){_DIGITISH}{{1,2}}\1{_DIGITISH}{{4}}"
    rf"|{_DIGITISH}{{4}}([/.-]){_DIGITISH}{{1,2}}\2{_DIGITISH}{{1,2}}"
)


def _clean_date_text(text: str) -> str:
    text = re.sub(r"(?<=[A-Za-z]{3})\.", "", text)  # "Apr." -> "Apr", "Sept." -> "Sept"
    text = " ".join(text.replace(",", " ").split())
    return re.sub(r"\s*([/.-])\s*", r"\1", text)  # "03 / 14 / 1961" -> "03/14/1961"


def _looks_like_ocr_noise(text: str) -> bool:
    """A numeric date with look-alike letters in digit positions, e.g. "O3/14/1961".

    Only used to pick a clearer issue code. The letters are never replaced.
    """
    return bool(_NUMERIC_DATE_SHAPE.fullmatch(text)) and any(c.isalpha() for c in text)


def _parse_date(text: str) -> date | None:
    for fmt in DOB_FORMATS:
        if fmt == "%Y%m%d" and not re.fullmatch(r"[0-9]{8}", text):
            continue  # strptime reads "1950112" as Nov 2 or Jan 12 by guessing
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
        text = _clean_date_text(str(raw).strip())
        dob = _parse_date(text)
        if dob is None:
            if _looks_like_ocr_noise(text):
                return Result(None, IssueCode.ocr_suspect)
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


# Credentials that are also real surnames (Do, Co, Pa ...).
SURNAME_LIKE_CREDENTIALS = frozenset({"DO", "CO", "PA", "PT", "OD", "DC", "MS", "OT"})


def _is_credential(token: str) -> bool:
    return re.sub(r"[.\-]", "", token).upper() in CREDENTIALS


def _reads_as_credential(token: str, caps_mean_credential: bool) -> bool | None:
    """True for a credential, False for a name, None when it can't be told apart.

    A surname-like credential ("DO") counts only when dotted ("D.O.") or written in
    capitals where capitals stand out (after a comma, or after a mixed-case name).
    "Do" in title case is a surname.
    """
    if not _is_credential(token):
        return False
    if re.sub(r"[.\-]", "", token).upper() not in SURNAME_LIKE_CREDENTIALS or "." in token:
        return True
    if token.isupper():
        return True if caps_mean_credential else None
    return False


class _Ambiguous(Exception):
    pass


def _strip_credentials(name: str) -> str:
    """Drop trailing credentials: "John Smith, MD" / "Jane Roe D.P.M." -> the name.

    After a comma, a part is dropped only if every token in it is a credential, so
    "Smith, John" is kept. Without a comma, a trailing credential is dropped only
    while at least 2 tokens remain, so the surname in "John Do" is kept. An all-caps
    name ending in a surname-like credential ("MINH ANH DO") raises `_Ambiguous`.
    """
    parts = [p.strip() for p in name.split(",")]
    while len(parts) > 1 and all(_reads_as_credential(t, True) for t in parts[-1].split()):
        parts.pop()
    if len(parts) > 1:
        return ", ".join(parts)
    tokens = parts[0].split()
    while len(tokens) > 2:
        mixed_case = any(c.islower() for c in " ".join(tokens[:-1]))
        verdict = _reads_as_credential(tokens[-1], mixed_case)
        if verdict is None:
            raise _Ambiguous
        if not verdict:
            break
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
    try:
        name = _strip_credentials(" ".join(str(raw).split()))
    except _Ambiguous:
        return Result(None, IssueCode.ambiguous)
    if not name or all(_is_credential(t) for t in name.replace(",", " ").split()):
        return Result(None, IssueCode.invalid_format)
    return _check_name(name, PROVIDER_NAME_MAX, extra_chars=",")


# --- "LAST, FIRST" patient names ---

PATIENT_NAME_FIELDS = ("patient_first_name", "patient_last_name")


GENERATIONAL_SUFFIXES = frozenset({"JR", "SR", "II", "III", "IV"})


def _is_initial(token: str) -> bool:
    return len(token.rstrip(".")) == 1 and token[0].isalpha()


def split_last_first(raw: str) -> tuple[str, str] | None:
    """Split "DOE, JANE M" into ("JANE", "DOE"). Returns None unless there is exactly one
    comma with text on both sides, and the text after it is more than a suffix (Jr, III).
    A trailing middle initial is dropped from the first name, but a lone initial is kept
    as the first name. Case is kept as written.
    """
    parts = [" ".join(p.split()) for p in raw.split(",")]
    if len(parts) != 2 or not all(parts):
        return None
    last, first = parts
    if all(t.rstrip(".").upper() in GENERATIONAL_SUFFIXES for t in first.split()):
        return None  # "Smith, Jr." is a suffix, not a first name
    tokens = first.split()
    if len(tokens) > 1 and _is_initial(tokens[-1]):
        tokens.pop()
    return " ".join(tokens), last


def _resolve_patient_names(raw: Mapping[str, object]) -> tuple[dict[str, object], list[Issue]]:
    """Fill both name fields from any "LAST, FIRST" value among them.

    Every reading of a field (its own value and any split) must agree, ignoring case.
    When they don't, the field gets an `ambiguous` issue and no value is picked.
    Returns the raw values to validate and the ambiguous issues.
    """
    out = dict(raw)
    splits = {}
    for field in PATIENT_NAME_FIELDS:
        value = raw.get(field)
        if isinstance(value, str) and "," in value:
            parts = split_last_first(value)
            if parts is not None:
                splits[field] = (value, parts)
    if not splits:
        return out, []

    issues: list[Issue] = []
    for index, field in enumerate(PATIENT_NAME_FIELDS):
        own = raw.get(field)
        readings: list[str] = []
        if field not in splits and not _blank(own):
            readings.append(" ".join(str(own).split()))
        readings += [parts[index] for _, parts in splits.values()]
        if len({r.casefold() for r in readings}) > 1:
            source = own if not _blank(own) else next(iter(splits.values()))[0]
            issues.append(Issue(field=field, code=IssueCode.ambiguous, raw_value=str(source)))
            out.pop(field, None)
        else:
            out[field] = readings[0]
    return out, issues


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

    A patient name written as "LAST, FIRST" fills both name fields (see
    `_resolve_patient_names`). Returns the values to store (None for anything missing,
    invalid or ambiguous) and one issue per such field, keeping the raw value for a reviewer.
    """
    original = raw
    raw, issues = _resolve_patient_names(raw)
    values: dict[str, Any] = {i.field: None for i in issues}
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
            if field in original and not _blank(original[field]):
                raw_value = original[field]  # keep what was written, not a split part
            raw_text = None if raw_value is None else str(raw_value)
            issues.append(Issue(field=field, code=result.issue, raw_value=raw_text))
    return values, issues
