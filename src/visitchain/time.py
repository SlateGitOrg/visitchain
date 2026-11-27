"""Browser timestamp decoding: WebKit time (Chromium) and PRTime (Firefox) to UTC."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

WEBKIT_EPOCH = datetime(1601, 1, 1, tzinfo=UTC)
UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _micros(delta: timedelta) -> int:
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


def webkit_to_datetime(value: int) -> datetime:
    """Microseconds since 1601-01-01 UTC to an aware UTC datetime."""
    return WEBKIT_EPOCH + timedelta(microseconds=value)


def prtime_to_datetime(value: int) -> datetime:
    """Microseconds since 1970-01-01 UTC to an aware UTC datetime."""
    return UNIX_EPOCH + timedelta(microseconds=value)


def datetime_to_webkit(moment: datetime) -> int:
    return _micros(moment.astimezone(UTC) - WEBKIT_EPOCH)


def datetime_to_prtime(moment: datetime) -> int:
    return _micros(moment.astimezone(UTC) - UNIX_EPOCH)


def format_utc(moment: datetime) -> str:
    """ISO 8601 with a fixed six-digit fraction and a Z suffix."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_utc(text: str) -> datetime:
    """Parse an ISO 8601 timestamp; a missing offset means UTC."""
    parsed = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)
