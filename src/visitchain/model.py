"""Browser-independent visit and download records."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from pathlib import Path

from .transitions import Transition


class HistoryError(Exception):
    """A history database could not be read."""


@dataclass(frozen=True)
class Visit:
    id: int
    url: str
    title: str
    time: datetime
    from_visit: int
    transition: Transition
    duration_us: int | None = None


@dataclass(frozen=True)
class Download:
    id: int
    filename: str
    target_path: str
    url: str
    url_chain: tuple[str, ...]
    start: datetime
    end: datetime | None
    total_bytes: int | None
    state: str
    tab_url: str
    referrer: str
    # First visit to look up when walking back: None when no page visit could be tied to it.
    anchor_visit_id: int | None
    anchor_via: str
    # Every top-level visit of the matched URL at or before the download (time order); more than
    # one means the anchor is the latest of several candidates, not a unique match.
    anchor_candidates: tuple[int, ...] = ()


@dataclass
class ProfileData:
    name: str
    browser: str
    source: Path
    visits: dict[int, Visit] = field(default_factory=dict)
    downloads: list[Download] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Visit id -> why it could not be read; lets a chain tell "unreadable" from "purged".
    skipped_visits: dict[int, str] = field(default_factory=dict)

    @cached_property
    def visits_by_url(self) -> dict[str, list[Visit]]:
        index: dict[str, list[Visit]] = {}
        for visit in self.visits.values():
            index.setdefault(visit.url, []).append(visit)
        for rows in index.values():
            rows.sort(key=lambda v: (v.time, v.id))
        return index
