"""Find and load every browser profile in a triage collection."""

from __future__ import annotations

import os
from pathlib import Path

from .chromium import read_chromium
from .firefox import read_firefox
from .model import HistoryError, ProfileData

CHROMIUM_FILE = "History"
FIREFOX_FILE = "places.sqlite"
MAX_DEPTH = 5


def discover(path: Path) -> list[tuple[str, str, Path]]:
    """Return (profile name, browser, database path) sorted by profile name."""
    path = Path(path)
    if path.is_file():
        browser = "firefox" if path.name == FIREFOX_FILE else "chromium"
        return [(path.parent.name or path.name, browser, path)]
    if not path.is_dir():
        raise HistoryError(f"{path}: no such file or directory")
    found: list[tuple[str, str, Path]] = []
    for root, dirs, files in os.walk(path):
        dirs.sort()
        rel = Path(root).relative_to(path)
        if len(rel.parts) > MAX_DEPTH:
            dirs.clear()
            continue
        name = rel.as_posix() if rel.parts else path.name
        for filename, browser in ((CHROMIUM_FILE, "chromium"), (FIREFOX_FILE, "firefox")):
            if filename in files:
                found.append((name, browser, Path(root) / filename))
    found.sort(key=lambda item: (item[0], item[1]))
    if not found:
        raise HistoryError(f"{path}: no Chromium History or Firefox places.sqlite found")
    return found


def load_collection(path: Path) -> list[ProfileData]:
    profiles = []
    for name, browser, db in discover(path):
        reader = read_firefox if browser == "firefox" else read_chromium
        profiles.append(reader(db, name))
    return profiles
