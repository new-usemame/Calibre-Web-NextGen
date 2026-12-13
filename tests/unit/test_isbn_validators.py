"""ISBN-10 and ISBN-13 validators accept only checksum-valid, cleanly separated values."""
import pytest

from cps.services import isbn_extract_worker


@pytest.mark.unit
@pytest.mark.parametrize("value, expected", [
    ("0-306-40615-2", "0306406152"),
    ("0-8044-2957-X", "080442957X"),
    ("0-8044-2957-x", "080442957X"),
    ("1505891604", "1505891604"),
    ("0\u00a0306\u201340615\u20142", "0306406152"),
    (" 0 306 40615 2 ", "0306406152"),
])
def test_valid_isbn10_is_normalized(value, expected):
    assert isbn_extract_worker._valid_isbn10(value) == expected


@pytest.mark.unit
@pytest.mark.parametrize("value", [
    "0306406153",           # wrong check digit
    "9780306406157",        # ISBN-13, not ISBN-10
    "0-306-40615",          # too short
    "0-306-40615-22",       # too long
    "0-306-40615-A",        # invalid final character
    "978/0306406157",       # punctuation is not a permitted separator
    "ISBN-ABC",
    "12345",
])
def test_invalid_isbn10_is_rejected(value):
    assert isbn_extract_worker._valid_isbn10(value) is None


@pytest.mark.unit
@pytest.mark.parametrize("value, expected", [
    ("978-0-306-40615-7", "9780306406157"),
    ("9781505891607", "9781505891607"),
    ("978 0 2413 6536 6", "9780241365366"),
    ("978-1-63343-633-6", "9781633436336"),
    ("978-1-4932-2397-8", "9781493223978"),
    ("979-10-90636-07-1", "9791090636071"),
    ("978\u00a00\u2013306\u201340615\u20137", "9780306406157"),
])
def test_valid_isbn13_is_normalized(value, expected):
    assert isbn_extract_worker._valid_isbn13(value) == expected


@pytest.mark.unit
@pytest.mark.parametrize("value", [
    "9780306406158",       # wrong check digit
    "0306406152",           # ISBN-10, not ISBN-13
    "978-0-306-40615-77",   # too long
    "978/0306406157",       # punctuation is not a permitted separator
    "12345",
    "ISBN-ABC",
])
def test_invalid_isbn13_is_rejected(value):
    assert isbn_extract_worker._valid_isbn13(value) is None


@pytest.mark.unit
@pytest.mark.parametrize("validator", [
    isbn_extract_worker._valid_isbn10,
    isbn_extract_worker._valid_isbn13,
])
@pytest.mark.parametrize("value", [None, "", 123])
def test_non_string_values_are_rejected(validator, value):
    assert validator(value) is None
