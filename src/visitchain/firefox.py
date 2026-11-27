"""Reader for a Firefox ``places.sqlite`` (moz_places, moz_historyvisits, moz_annos)."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import unquote

from .model import Download, HistoryError, ProfileData, Visit
from .sqlite_util import filename_of, open_copy
from .time import prtime_to_datetime
from .transitions import decode_firefox

DESTINATION = "downloads/destinationFileURI"
METADATA = "downloads/metaData"
DOWNLOAD_VISIT_TYPE = 7
_META_STATES = {0: "in_progress", 1: "complete", 2: "failed", 3: "cancelled", 4: "paused"}


def read_firefox(path: Path, name: str) -> ProfileData:
    profile = ProfileData(name=name, browser="firefox", source=path)
    with open_copy(path) as conn:
        tables = {
            row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if not {"moz_places", "moz_historyvisits"} <= tables:
            raise HistoryError(f"{path.name}: not a Firefox places database")
        place_of: dict[int, int] = {}
        for row in conn.execute(
            "SELECT v.id, v.from_visit, v.place_id, v.visit_date, v.visit_type, p.url, p.title "
            "FROM moz_historyvisits v JOIN moz_places p ON p.id = v.place_id ORDER BY v.id"
        ):
            try:
                when = prtime_to_datetime(row["visit_date"])
            except (OverflowError, ValueError, TypeError):
                profile.skipped_visits[row["id"]] = "unreadable visit_date"
                profile.warnings.append(f"visit {row['id']}: unreadable visit_date, skipped")
                continue
            place_of[row["id"]] = row["place_id"]
            profile.visits[row["id"]] = Visit(
                id=row["id"],
                url=row["url"],
                title=row["title"] or "",
                time=when,
                from_visit=row["from_visit"] or 0,
                transition=decode_firefox(row["visit_type"] or 0),
            )
        if {"moz_annos", "moz_anno_attributes"} <= tables:
            _read_downloads(conn, profile, place_of)
    return profile


def _annotations(conn, attribute: str) -> dict[int, str]:
    rows = conn.execute(
        "SELECT a.place_id, a.content FROM moz_annos a "
        "JOIN moz_anno_attributes n ON n.id = a.anno_attribute_id "
        "WHERE n.name = ? ORDER BY a.id",
        (attribute,),
    )
    return {row["place_id"]: row["content"] or "" for row in rows}


def _read_downloads(conn, profile: ProfileData, place_of: dict[int, int]) -> None:
    destinations = _annotations(conn, DESTINATION)
    metadata = _annotations(conn, METADATA)
    for visit in sorted(profile.visits.values(), key=lambda v: v.id):
        if visit.transition.raw != DOWNLOAD_VISIT_TYPE:
            continue
        place = place_of[visit.id]
        if place not in destinations:
            continue
        destination = unquote(destinations[place])
        meta = _parse_meta(metadata.get(place, ""))
        end = None
        if isinstance(meta.get("endTime"), int):
            end = prtime_to_millis(meta["endTime"])
        profile.downloads.append(
            Download(
                id=visit.id,
                filename=filename_of(destination),
                target_path=destination,
                url=visit.url,
                url_chain=(visit.url,),
                start=visit.time,
                end=end,
                total_bytes=meta.get("fileSize") if isinstance(meta.get("fileSize"), int) else None,
                state=_META_STATES.get(meta.get("state"), "unknown"),
                tab_url="",
                referrer="",
                anchor_visit_id=visit.from_visit or None,
                anchor_via="from_visit" if visit.from_visit else "none",
            )
        )


def _parse_meta(content: str) -> dict:
    try:
        parsed = json.loads(content) if content else {}
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def prtime_to_millis(value: int):
    """Firefox download metadata stores endTime in milliseconds since the Unix epoch."""
    return prtime_to_datetime(value * 1000)
