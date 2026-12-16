from datetime import date

import pytest

from app.validators import (
    IssueCode,
    validate_dob,
    validate_fields,
    validate_npi,
    validate_patient_name,
    validate_provider_name,
)

TODAY = date(2026, 12, 16)


# --- NPI ---


@pytest.mark.parametrize("raw", ["1234567893", "1245319599", " 1234567893 ", "1234-567-893"])
def test_npi_valid(raw):
    assert validate_npi(raw) == (raw.strip().replace("-", ""), None)


def test_npi_bad_check_digit_fails():
    assert validate_npi("9182734556") == (None, IssueCode.invalid_npi_checksum)


@pytest.mark.parametrize("raw", ["123456789", "12345678901", "12345678AB", "NPI 1234567893"])
def test_npi_not_ten_digits(raw):
    assert validate_npi(raw) == (None, IssueCode.invalid_format)


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_npi_missing(raw):
    assert validate_npi(raw) == (None, IssueCode.missing)


# --- DOB ---


@pytest.mark.parametrize(
    "raw",
    [
        "1950-04-02",
        "04/02/1950",
        "4/2/1950",
        "04-02-1950",
        "04.02.1950",
        "April 2, 1950",
        "Apr 2 1950",
        "Apr. 2, 1950",
        "02-Apr-1950",
        "2 April 1950",
        "  04/02/1950 ",
        date(1950, 4, 2),
    ],
)
def test_dob_common_formats(raw):
    assert validate_dob(raw, today=TODAY) == (date(1950, 4, 2), None)


@pytest.mark.parametrize(
    "raw",
    [
        "02/30/1950",  # impossible day
        "13/01/1950",  # impossible month
        "25/12/1950",  # day-first: not guessed
        "04/02/50",  # two-digit year: not guessed
        "unknown",
        "1950",
    ],
)
def test_dob_unparseable_is_invalid_format(raw):
    assert validate_dob(raw, today=TODAY) == (None, IssueCode.invalid_format)


@pytest.mark.parametrize("raw", ["2026-12-17", "2099-01-01", "1905-12-16"])
def test_dob_future_or_over_120_is_implausible(raw):
    assert validate_dob(raw, today=TODAY) == (None, IssueCode.implausible_date)


@pytest.mark.parametrize("raw", ["2026-12-16", "1906-12-16"])
def test_dob_boundaries_are_valid(raw):
    value, issue = validate_dob(raw, today=TODAY)
    assert issue is None
    assert value == date.fromisoformat(raw)


@pytest.mark.parametrize("raw", [None, "", "  "])
def test_dob_missing(raw):
    assert validate_dob(raw, today=TODAY) == (None, IssueCode.missing)


# --- Names ---


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Jane  ", "Jane"),
        ("Mary   Ann", "Mary Ann"),
        ("O'Brien", "O'Brien"),
        ("Smith-Jones", "Smith-Jones"),
        ("José", "José"),
        ("Do", "Do"),  # a surname, never treated as a credential
    ],
)
def test_patient_name_valid(raw, expected):
    assert validate_patient_name(raw) == (expected, None)


@pytest.mark.parametrize("raw", ["J0hn", "123", "Jane3", "Jane@Doe", "---"])
def test_patient_name_invalid(raw):
    assert validate_patient_name(raw) == (None, IssueCode.invalid_format)


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_patient_name_missing(raw):
    assert validate_patient_name(raw) == (None, IssueCode.missing)


def test_patient_name_too_long():
    assert validate_patient_name("A" * 101) == (None, IssueCode.invalid_format)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("John Smith, MD", "John Smith"),
        ("John Smith MD", "John Smith"),
        ("Jane Roe D.P.M.", "Jane Roe"),
        ("Jane Roe, DPM", "Jane Roe"),
        ("Jane Roe, M.D., FACS", "Jane Roe"),
        ("Amy Lee PA-C", "Amy Lee"),
        ("Amy Lee, NP", "Amy Lee"),
        ("Dr. John Smith", "Dr. John Smith"),
        ("  John   Smith  ", "John Smith"),
        ("Smith, John", "Smith, John"),  # last-first order is kept as written
        ("Smith, John, MD", "Smith, John"),
        ("John Do", "John Do"),  # stripping would leave one token: not a credential
    ],
)
def test_provider_name_strips_credentials(raw, expected):
    assert validate_provider_name(raw) == (expected, None)


@pytest.mark.parametrize("raw", ["MD", "D.P.M.", "Dr 5mith", "John Smith 2", "123"])
def test_provider_name_invalid(raw):
    assert validate_provider_name(raw) == (None, IssueCode.invalid_format)


def test_provider_name_missing():
    assert validate_provider_name("  ") == (None, IssueCode.missing)


# --- Whole order ---

GOOD = {
    "patient_first_name": "Jane",
    "patient_last_name": "Doe",
    "patient_dob": "04/02/1950",
    "provider_name": "John Smith, MD",
    "provider_npi": "1234567893",
}


def test_validate_fields_all_valid():
    values, issues = validate_fields(GOOD, today=TODAY)
    assert issues == []
    assert values == {
        "patient_first_name": "Jane",
        "patient_last_name": "Doe",
        "patient_dob": date(1950, 4, 2),
        "provider_name": "John Smith",
        "provider_npi": "1234567893",
    }


def test_validate_fields_invalid_becomes_none_with_issue():
    raw = {**GOOD, "provider_npi": "9182734556", "patient_dob": "25/12/1950"}
    values, issues = validate_fields(raw, today=TODAY)
    assert values["provider_npi"] is None
    assert values["patient_dob"] is None
    assert values["patient_first_name"] == "Jane"
    assert {(i.field, i.code, i.raw_value) for i in issues} == {
        ("provider_npi", IssueCode.invalid_npi_checksum, "9182734556"),
        ("patient_dob", IssueCode.invalid_format, "25/12/1950"),
    }


def test_validate_fields_missing_is_an_issue():
    values, issues = validate_fields({**GOOD, "patient_last_name": None}, today=TODAY)
    assert values["patient_last_name"] is None
    assert [(i.field, i.code) for i in issues] == [("patient_last_name", IssueCode.missing)]


def test_validate_fields_only_checks_given_keys():
    values, issues = validate_fields({"provider_npi": "1234567893"}, today=TODAY)
    assert values == {"provider_npi": "1234567893"}
    assert issues == []


def test_issue_to_dict():
    _, issues = validate_fields({"provider_npi": "9182734556"}, today=TODAY)
    assert issues[0].to_dict() == {
        "field": "provider_npi",
        "code": "invalid_npi_checksum",
        "raw_value": "9182734556",
        "evidence": None,
        "page": None,
    }


# --- "LAST, FIRST" patient names ---

NAMES = ("patient_first_name", "patient_last_name")


def _names(raw: dict) -> tuple[dict, list]:
    values, issues = validate_fields(raw, today=TODAY)
    return {k: values.get(k) for k in NAMES}, [(i.field, i.code) for i in issues]


@pytest.mark.parametrize(
    ("raw", "first", "last"),
    [
        ("DOE, JANE M", "JANE", "DOE"),
        ("Roe, Ann B.", "Ann", "Roe"),
        ("Kowalski, Mary Ann", "Mary Ann", "Kowalski"),
        ("O'Brien-Hale, Siobhan", "Siobhan", "O'Brien-Hale"),
        ("  Nguyen ,  Bao   T  ", "Bao", "Nguyen"),
        ("Li, M", "M", "Li"),  # a lone initial is the first name, not dropped
    ],
)
def test_last_comma_first_is_split(raw, first, last):
    assert _names({"patient_first_name": raw, "patient_last_name": raw}) == (
        {"patient_first_name": first, "patient_last_name": last},
        [],
    )


@pytest.mark.parametrize("field", NAMES)
def test_split_fills_the_other_name_field(field):
    other = next(f for f in NAMES if f != field)
    for blank in (None, "", "  "):
        assert _names({field: "Okafor, Chidi", other: blank}) == (
            {"patient_first_name": "Chidi", "patient_last_name": "Okafor"},
            [],
        )
    # The other field absent (e.g. a PATCH of one field) is filled too.
    values, issues = validate_fields({field: "Okafor, Chidi"}, today=TODAY)
    assert values == {"patient_first_name": "Chidi", "patient_last_name": "Okafor"}
    assert issues == []


def test_split_agreeing_with_other_field_keeps_it():
    assert _names({"patient_first_name": "Chidi", "patient_last_name": "OKAFOR, CHIDI E"}) == (
        {"patient_first_name": "Chidi", "patient_last_name": "OKAFOR"},
        [],
    )


def test_split_conflicting_with_other_field_is_ambiguous():
    values, issues = validate_fields(
        {"patient_first_name": "Ngozi", "patient_last_name": "Okafor, Chidi"}, today=TODAY
    )
    assert values["patient_first_name"] is None
    assert values["patient_last_name"] == "Okafor"
    assert [(i.field, i.code, i.raw_value) for i in issues] == [
        ("patient_first_name", IssueCode.ambiguous, "Ngozi")
    ]


def test_two_different_comma_names_are_ambiguous():
    _, issues = _names({"patient_first_name": "Okafor, Chidi", "patient_last_name": "Eze, Chidi"})
    assert issues == [("patient_last_name", IssueCode.ambiguous)]


@pytest.mark.parametrize("raw", ["Okafor, Chidi, Jr", ", Chidi", "Okafor,", ","])
def test_unsplittable_comma_name_is_invalid(raw):
    _, issues = _names({"patient_last_name": raw})
    assert issues == [("patient_last_name", IssueCode.invalid_format)]


def test_names_without_comma_are_not_split():
    assert _names({"patient_first_name": "Chidi Emeka", "patient_last_name": "Okafor"}) == (
        {"patient_first_name": "Chidi Emeka", "patient_last_name": "Okafor"},
        [],
    )


# --- OCR noise in dates ---


@pytest.mark.parametrize(
    "raw",
    [
        "O3/14/1961",  # letter O for zero
        "o3/14/1961",
        "03/l4/1961",  # lowercase L for one
        "03/14/196I",  # capital I for one
        "O3-14-1961",
        "1961-O3-14",
        "O7.2O.1984",
        "O9/O9/2OO1",
    ],
)
def test_dob_letters_in_digit_positions_are_flagged_not_fixed(raw):
    assert validate_dob(raw, today=TODAY) == (None, IssueCode.ocr_suspect)


@pytest.mark.parametrize(
    "raw", ["03 / 14 / 1961", "03/14 /1961", "03- 14 -1961", "1961 - 03 - 14", "03 .14. 1961"]
)
def test_dob_stray_spaces_around_separators_are_parsed(raw):
    assert validate_dob(raw, today=TODAY) == (date(1961, 3, 14), None)


@pytest.mark.parametrize("raw", ["Oct 3 1961", "3 Oct 1961", "October 3, 1961"])
def test_dob_month_names_are_not_mistaken_for_ocr_noise(raw):
    assert validate_dob(raw, today=TODAY) == (date(1961, 10, 3), None)


@pytest.mark.parametrize("raw", ["O3/14/61", "XX/14/1961", "O3/14/1961/2"])
def test_dob_other_noise_stays_invalid_format(raw):
    assert validate_dob(raw, today=TODAY) == (None, IssueCode.invalid_format)


def test_ocr_suspect_keeps_raw_value():
    _, issues = validate_fields({"patient_dob": "O3/14/1961"}, today=TODAY)
    assert [(i.field, i.code, i.raw_value) for i in issues] == [
        ("patient_dob", IssueCode.ocr_suspect, "O3/14/1961")
    ]


# --- Review fixes: values that must not be guessed ---


@pytest.mark.parametrize("raw", ["１２３４５６７８９３", "١٢٣٤٥٦٧٨٩٣"])  # full-width, Arabic-Indic
def test_npi_non_ascii_digits_are_invalid(raw):
    assert validate_npi(raw) == (None, IssueCode.invalid_format)


def test_dob_compact_eight_digits_is_parsed():
    assert validate_dob("19500402", today=TODAY) == (date(1950, 4, 2), None)


@pytest.mark.parametrize("raw", ["1950112", "1950412", "195042"])  # 1950-11-02 or 1950-01-12?
def test_dob_compact_with_missing_digit_is_invalid(raw):
    assert validate_dob(raw, today=TODAY) == (None, IssueCode.invalid_format)


@pytest.mark.parametrize("raw", ["Smith, Jr.", "Smith, JR", "King, III", "Ford, Sr", "Lee, IV"])
def test_suffix_after_comma_is_not_a_first_name(raw):
    values, issues = _names({"patient_last_name": raw})
    assert values.get("patient_first_name") is None
    assert values.get("patient_last_name") is None
    assert issues == [("patient_last_name", IssueCode.invalid_format)]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Minh Anh Do", "Minh Anh Do"),  # Do is a surname
        ("Mary Ann Co", "Mary Ann Co"),
        ("Jane Lee Pa", "Jane Lee Pa"),
        ("John Smith DO", "John Smith"),  # upper case after a mixed-case name: credential
        ("John Smith D.O.", "John Smith"),  # dotted: credential
        ("Minh Do, DO", "Minh Do"),  # after a comma: credential
        ("JOHN SMITH MD", "JOHN SMITH"),  # MD is never a surname
    ],
)
def test_surname_like_credentials(raw, expected):
    assert validate_provider_name(raw) == (expected, None)


@pytest.mark.parametrize("raw", ["MINH ANH DO", "MARY ANN CO", "JOHN SMITH PT"])
def test_all_caps_surname_or_credential_is_ambiguous(raw):
    assert validate_provider_name(raw) == (None, IssueCode.ambiguous)
