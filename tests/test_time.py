from datetime import UTC, datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st

from visitchain.time import (
    datetime_to_prtime,
    datetime_to_webkit,
    format_utc,
    parse_utc,
    prtime_to_datetime,
    webkit_to_datetime,
)

EXPECTED = "2026-03-14T09:30:05.250000Z"


def test_webkit_time_converts_to_utc():
    assert format_utc(webkit_to_datetime(13417954205250000)) == EXPECTED


def test_prtime_converts_to_utc():
    assert format_utc(prtime_to_datetime(1773480605250000)) == EXPECTED


def test_webkit_zero_is_1601_epoch():
    assert format_utc(webkit_to_datetime(0)) == "1601-01-01T00:00:00.000000Z"


def test_webkit_and_prtime_differ_by_the_11644473600_second_offset():
    assert 13417954205250000 - 1773480605250000 == 11_644_473_600_000_000


def test_format_always_has_six_fraction_digits():
    assert format_utc(datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)) == "2026-01-02T03:04:05.000000Z"


@pytest.mark.parametrize(
    "text",
    ["2026-03-14T09:30:05.250000Z", "2026-03-14T10:30:05.25+01:00", "2026-03-14T09:30:05.25"],
)
def test_parse_utc_normalises_offsets(text):
    assert format_utc(parse_utc(text)) == EXPECTED


@given(st.integers(min_value=0, max_value=20_000_000_000_000_000))
def test_webkit_roundtrip(value):
    assert datetime_to_webkit(webkit_to_datetime(value)) == value


@given(st.integers(min_value=0, max_value=250_000_000_000_000))
def test_prtime_roundtrip(value):
    assert datetime_to_prtime(prtime_to_datetime(value)) == value
