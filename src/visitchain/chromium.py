"""Reader for a Chromium ``History`` database (urls, visits, downloads, downloads_url_chains)."""

from __future__ import annotations

import bisect
from pathlib import Path

from .model import Download, HistoryError, ProfileData, Visit
from .sqlite_util import columns, filename_of, open_copy
from .time import webkit_to_datetime
from .transitions import decode_chromium

DOWNLOAD_STATES = {0: "in_progress", 1: "complete", 2: "cancelled", 3: "interrupted"}
_SUBFRAME_CORES = {"auto_subframe", "manual_subframe"}


def read_chromium(path: Path, name: str) -> ProfileData:
    profile = ProfileData(name=name, browser="chromium", source=path)
    with open_copy(path) as conn:
        tables = {
            row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if not {"urls", "visits"} <= tables:
            raise HistoryError(f"{path.name}: not a Chromium History database (no urls/visits)")
        _read_visits(conn, profile)
        chains: dict[int, list[str]] = {}
        if "downloads_url_chains" in tables:
            for row in conn.execute(
                "SELECT id, url FROM downloads_url_chains ORDER BY id, chain_index"
            ):
                chains.setdefault(row["id"], []).append(row["url"])
        if "downloads" in tables:
            _read_downloads(conn, profile, chains)
    return profile


def _read_visits(conn, profile: ProfileData) -> None:
    rows = conn.execute(
        "SELECT v.id, v.visit_time, v.from_visit, v.transition, v.visit_duration, u.url, u.title "
        "FROM visits v LEFT JOIN urls u ON u.id = v.url ORDER BY v.id"
    )
    for row in rows:
        if row["url"] is None:
            _skip_visit(profile, row["id"], "no matching urls row")
            continue
        try:
            when = webkit_to_datetime(row["visit_time"])
        except (OverflowError, ValueError, TypeError):
            _skip_visit(profile, row["id"], "unreadable visit_time")
            continue
        profile.visits[row["id"]] = Visit(
            id=row["id"],
            url=row["url"],
            title=row["title"] or "",
            time=when,
            from_visit=row["from_visit"] or 0,
            transition=decode_chromium(row["transition"] or 0),
            duration_us=row["visit_duration"],
        )


def _skip_visit(profile: ProfileData, visit_id: int, reason: str) -> None:
    profile.skipped_visits[visit_id] = reason
    profile.warnings.append(f"visit {visit_id}: {reason}, skipped")


def _read_downloads(conn, profile: ProfileData, chains: dict[int, list[str]]) -> None:
    have = columns(conn, "downloads")

    def pick(name: str) -> str:
        return name if name in have else f"NULL AS {name}"

    wanted = [
        "id", "start_time", "end_time", "total_bytes", "state", "target_path", "current_path",
        "tab_url", "tab_referrer_url", "referrer",
    ]  # fmt: skip
    query = "SELECT " + ", ".join(pick(c) for c in wanted) + " FROM downloads ORDER BY id"
    for row in conn.execute(query):
        try:
            start = webkit_to_datetime(row["start_time"])
            end = webkit_to_datetime(row["end_time"]) if row["end_time"] else None
        except (OverflowError, ValueError, TypeError):
            profile.warnings.append(f"download {row['id']}: unreadable time, skipped")
            continue
        chain = tuple(chains.get(row["id"], ()))
        target = row["target_path"] or row["current_path"] or ""
        tab_url = row["tab_url"] or ""
        anchor, via, candidates = _resolve_anchor(profile, tab_url, chain, start)
        profile.downloads.append(
            Download(
                id=row["id"],
                filename=filename_of(target) or filename_of(chain[-1] if chain else ""),
                target_path=target,
                url=chain[-1] if chain else "",
                url_chain=chain,
                start=start,
                end=end,
                total_bytes=row["total_bytes"],
                state=DOWNLOAD_STATES.get(row["state"], f"state_{row['state']}"),
                tab_url=tab_url,
                referrer=row["tab_referrer_url"] or "",
                anchor_visit_id=anchor,
                anchor_via=via,
                anchor_candidates=candidates,
            )
        )


def _resolve_anchor(profile: ProfileData, tab_url: str, chain: tuple[str, ...], start):
    """Latest top-level visit of the tab URL (else a chain URL, last first) at or before start.

    Also returns every such visit, so a caller can see when the match was one of several.
    """
    candidates = [("tab_url", tab_url)] if tab_url else []
    candidates += [("url_chain", url) for url in reversed(chain)]
    for via, url in candidates:
        rows = [
            v
            for v in profile.visits_by_url.get(url, ())
            if v.transition.core not in _SUBFRAME_CORES
        ]
        times = [v.time for v in rows]
        index = bisect.bisect_right(times, start)
        if index:
            return rows[index - 1].id, via, tuple(v.id for v in rows[:index])
    return None, "none", ()
