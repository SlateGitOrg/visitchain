"""Merge visits and downloads from every profile into one UTC timeline."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .model import ProfileData


@dataclass(frozen=True)
class Event:
    time: datetime
    profile: str
    browser: str
    kind: str  # "visit" | "download"
    id: int
    url: str
    detail: str


def build_timeline(profiles: list[ProfileData], around: datetime, minutes: int) -> list[Event]:
    """Events within ``minutes`` of ``around``, sorted by (time, profile, kind, id)."""
    low, high = around - timedelta(minutes=minutes), around + timedelta(minutes=minutes)
    events: list[Event] = []
    for profile in profiles:
        for visit in profile.visits.values():
            if low <= visit.time <= high:
                events.append(
                    Event(visit.time, profile.name, profile.browser, "visit", visit.id, visit.url,
                          visit.transition.kind)
                )  # fmt: skip
        if profile.browser == "chromium":  # Firefox downloads already appear as type-7 visits
            for download in profile.downloads:
                if low <= download.start <= high:
                    events.append(
                        Event(download.start, profile.name, profile.browser, "download",
                              download.id, download.url, download.filename)
                    )  # fmt: skip
    events.sort(key=lambda e: (e.time, e.profile, e.kind != "visit", e.id))
    return events
