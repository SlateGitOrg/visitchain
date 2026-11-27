"""Seeded generator for Chromium and Firefox profile databases with planted download chains.

Each profile holds seven days of browsing sessions (about 3,000 visits) plus five planted
scenarios. The ground truth is returned and written next to the profiles as ground_truth.json.
"""

from __future__ import annotations

import json
import random
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote_plus

from . import transitions as tr
from .time import datetime_to_prtime, datetime_to_webkit

SEED = 137
TARGET_VISITS = 3000
START = datetime(2026, 3, 7, tzinfo=UTC)
WEEK = timedelta(days=7)
CHROMIUM_PROFILE = "chromium-default"
FIREFOX_PROFILE = "firefox-default"

INVOICE_FILE = "invoice_0423.zip"
MSI_FILE = "setup.msi"
TRUNCATED_FILE = "cadtool_setup.exe"
BENIGN_FILE = "install-guide.pdf"
BACKFORWARD_FILE = "hashcheck.zip"

FORUM_URL = "https://forum.example.net/threads/free-cad-tools"

SITES = [
    "news.example.com", "docs.example.org", "shop.example.com", "mail.example.net",
    "wiki.example.org", "video.example.com", "maps.example.net", "code.example.dev",
    "bank.example.com", "weather.example.net", "recipes.example.org", "travel.example.com",
    "sports.example.net", "music.example.com", "jobs.example.org", "learn.example.dev",
    "photos.example.com", "calendar.example.net", "forum.example.org", "stocks.example.com",
]  # fmt: skip
SECTIONS = ["article", "item", "post", "page", "view", "topic", "guide", "profile", "list"]
ENGINES = [
    "https://www.google.com/search?q={}",
    "https://www.bing.com/search?q={}",
    "https://duckduckgo.com/?q={}",
]
TERMS = [
    "weather tomorrow", "python dict merge", "cheap flights", "pasta recipe", "team standup notes",
    "train times", "laptop deals", "markdown cheatsheet", "movie showtimes", "tax deadline",
]  # fmt: skip


@dataclass
class Ev:
    """A visit in generator space; ``kind`` is browser independent."""

    key: str
    time: datetime
    url: str
    # typed bookmark link external search server_redirect client_redirect back_forward download
    kind: str
    from_key: str | None = None
    title: str = ""
    written: bool = True
    dest: str | None = None
    size: int | None = None


@dataclass
class DownloadSpec:
    filename: str
    start: datetime
    chain_urls: list[str]
    tab_url: str
    referrer: str
    size: int
    mime: str


def _title(url: str) -> str:
    host = url.split("/")[2]
    return f"{host} - page"


def _background(rng: random.Random, count: int, tag: str, allow_back: bool) -> list[Ev]:
    events: list[Ev] = []
    url_of: dict[str, str] = {}

    def add(kind: str, url: str, from_key: str | None, when: datetime) -> str:
        key = f"{tag}{len(events)}"
        events.append(Ev(key, when, url, kind, from_key, _title(url)))
        url_of[key] = url
        return key

    while len(events) < count:
        moment = START + timedelta(seconds=rng.randrange(0, int(WEEK.total_seconds()) - 3600))
        site = rng.choice(SITES)
        start_kind = rng.choices(["typed", "bookmark", "search", "external"], [4, 3, 4, 1])[0]
        if start_kind == "search":
            engine = rng.choice(ENGINES).format(quote_plus(rng.choice(TERMS)))
            prev = add("search", engine, None, moment)
        elif start_kind == "external":
            deep = f"https://{site}/{rng.choice(SECTIONS)}/{rng.randrange(5000)}"
            prev = add("external", deep, None, moment)
        else:
            prev = add(start_kind, f"https://{site}/", None, moment)
        previous_page = None
        for _ in range(rng.randint(0, 9)):
            moment += timedelta(seconds=rng.randint(2, 240), microseconds=rng.randrange(1000))
            if allow_back and previous_page and rng.random() < 0.05:
                prev = add("back_forward", url_of[previous_page], previous_page, moment)
                continue
            previous_page = prev
            site = rng.choice(SITES) if rng.random() < 0.3 else site
            url = f"https://{site}/{rng.choice(SECTIONS)}/{rng.randrange(5000)}"
            prev = add("link", url, prev, moment)
            if rng.random() < 0.06:
                moment += timedelta(milliseconds=rng.randint(80, 400))
                prev = add("server_redirect", url + "?r=1", prev, moment)
    return events[:count]


# --- planted scenarios -------------------------------------------------------------------------


def _chromium_planted() -> tuple[list[Ev], list[DownloadSpec], list[dict]]:
    ev: list[Ev] = []
    downloads: list[DownloadSpec] = []
    truth: list[dict] = []

    # (1) mail-client link: shortener, two server redirects, client redirect, then the download.
    t = datetime(2026, 3, 12, 9, 41, 2, tzinfo=UTC)
    urls = [
        "https://lnk.example/3fQ9a",
        "https://track.mailmetrics.example/c?u=3fQ9a",
        "https://invoice-portal.example/redir?id=0423",
        "https://secure-invoice-view.example/doc/0423",
    ]
    kinds = ["external", "server_redirect", "server_redirect", "client_redirect"]
    offsets = [0, 0.3, 0.6, 2.1]
    for i, (kind, url, off) in enumerate(zip(kinds, urls, offsets, strict=True)):
        ev.append(Ev(f"s1-{i}", t + timedelta(seconds=off), url, kind,
                     f"s1-{i - 1}" if i else None, _title(url)))  # fmt: skip
    downloads.append(DownloadSpec(
        INVOICE_FILE, t + timedelta(seconds=16),
        ["https://secure-invoice-view.example/dl/invoice_0423.zip"], urls[-1], "", 482113,
        "application/zip"))  # fmt: skip
    truth.append({"scenario": 1, "download": INVOICE_FILE, "root_class": "external application",
                  "steps": urls, "server_redirects": 2, "client_redirects": 1})  # fmt: skip

    # (3) chain whose from_visit points to a purged visit; the referrer URL is still in history.
    ev.append(Ev("s3-r", datetime(2026, 3, 8, 17, 20, tzinfo=UTC), FORUM_URL, "bookmark", None,
                 "Free CAD tools - forum"))  # fmt: skip
    ev.append(Ev("s3-p", datetime(2026, 3, 9, 10, 5, tzinfo=UTC), FORUM_URL, "bookmark", None,
                 "Free CAD tools - forum", written=False))  # fmt: skip
    landing = "https://cadtools-mirror.example/get/cadtool"
    page = landing + "/download"
    ev.append(Ev("s3-l", datetime(2026, 3, 9, 10, 6, 11, tzinfo=UTC), landing, "link", "s3-p",
                 _title(landing)))  # fmt: skip
    ev.append(Ev("s3-d", datetime(2026, 3, 9, 10, 6, 20, tzinfo=UTC), page, "link", "s3-l",
                 _title(page)))  # fmt: skip
    downloads.append(DownloadSpec(
        TRUNCATED_FILE, datetime(2026, 3, 9, 10, 6, 40, tzinfo=UTC),
        ["https://cadtools-mirror.example/files/cadtool_setup.exe"], page, FORUM_URL, 9120400,
        "application/x-msdownload"))  # fmt: skip
    truth.append({"scenario": 3, "download": TRUNCATED_FILE, "root_class": "truncated",
                  "steps": [landing, page], "stitched_root_class": "bookmark",
                  "stitched_extra_hop": FORUM_URL})  # fmt: skip

    # (4) benign download from a typed URL.
    typed = "https://docs.example.org/guides/install-python"
    ev.append(Ev("s4-0", datetime(2026, 3, 10, 14, 12, tzinfo=UTC), typed, "typed", None,
                 "Install guide"))  # fmt: skip
    downloads.append(DownloadSpec(
        BENIGN_FILE, datetime(2026, 3, 10, 14, 12, 41, tzinfo=UTC),
        ["https://docs.example.org/files/install-guide.pdf"], typed, "", 903221,
        "application/pdf"))  # fmt: skip
    truth.append({"scenario": 4, "download": BENIGN_FILE, "root_class": "typed", "steps": [typed]})

    # (5) download from a page reached by back/forward navigation.
    hub = "https://downloads-hub.example/"
    a = "https://downloads-hub.example/tools/hashcheck"
    b = "https://downloads-hub.example/tools/other"
    base = datetime(2026, 3, 11, 11, 0, tzinfo=UTC)
    ev.append(Ev("s5-t", base, hub, "typed", None, "Downloads hub"))
    ev.append(Ev("s5-a", base + timedelta(minutes=1), a, "link", "s5-t", _title(a)))
    ev.append(Ev("s5-b", base + timedelta(minutes=3), b, "link", "s5-a", _title(b)))
    ev.append(Ev("s5-a2", base + timedelta(minutes=4), a, "back_forward", "s5-t", _title(a)))
    downloads.append(DownloadSpec(
        BACKFORWARD_FILE, base + timedelta(minutes=5), [a.replace("tools", "files") + ".zip"], a,
        "", 15332, "application/zip"))  # fmt: skip
    truth.append({"scenario": 5, "download": BACKFORWARD_FILE, "root_class": "typed",
                  "steps": [hub, a]})  # fmt: skip
    return ev, downloads, truth


def _firefox_planted() -> tuple[list[Ev], list[dict]]:
    t = datetime(2026, 3, 11, 15, 30, tzinfo=UTC)
    urls = [
        "https://www.google.com/search?q=notepad+plus+plus+download",
        "https://www.googleadservices.com/pagead/aclk?sa=L&ai=Ce3dQ",
        "https://notepad-pluss-plus.example/",
        "https://dl.notepad-pluss-plus.example/get?f=setup",
    ]
    kinds = ["search", "link", "link", "server_redirect"]
    offsets = [0, 6, 9, 11]
    ev = []
    for i, (kind, url, off) in enumerate(zip(kinds, urls, offsets, strict=True)):
        ev.append(Ev(f"f2-{i}", t + timedelta(seconds=off), url, kind,
                     f"f2-{i - 1}" if i else None, _title(url)))  # fmt: skip
    file_url = "https://dl.notepad-pluss-plus.example/files/setup.msi"
    ev.append(Ev("f2-dl", t + timedelta(seconds=12), file_url, "download", "f2-3", MSI_FILE,
                 dest="file:///C:/Downloads/setup.msi", size=3894272))  # fmt: skip
    truth = [{"scenario": 2, "download": MSI_FILE, "root_class": "search", "steps": urls,
              "typosquat_host": "notepad-pluss-plus.example"}]  # fmt: skip
    return ev, truth


# --- writers -----------------------------------------------------------------------------------


def _assign_ids(events: list[Ev]) -> dict[str, int]:
    order = sorted(range(len(events)), key=lambda i: (events[i].time, i))
    return {events[i].key: n for n, i in enumerate(order, start=1)}


def _chromium_raw(ev: Ev, has_redirect_child: bool) -> int:
    core = {"typed": 1, "bookmark": 2, "search": 5}.get(ev.kind, 0)
    q = 0
    if ev.kind in ("typed", "search"):
        q |= tr.FROM_ADDRESS_BAR
    if ev.kind == "back_forward":
        q |= tr.FORWARD_BACK
    if ev.kind == "server_redirect":
        q |= tr.SERVER_REDIRECT_BIT
    elif ev.kind == "client_redirect":
        q |= tr.CLIENT_REDIRECT_BIT
    else:
        q |= tr.CHAIN_START
    if not has_redirect_child:
        q |= tr.CHAIN_END
    return core | q


_FIREFOX_TYPE = {
    "typed": 2, "search": 2, "bookmark": 3, "link": 1, "external": 1, "back_forward": 1,
    "client_redirect": 1, "server_redirect": 6, "download": 7,
}  # fmt: skip

CHROMIUM_SCHEMA = """
CREATE TABLE urls (id INTEGER PRIMARY KEY AUTOINCREMENT, url LONGVARCHAR, title LONGVARCHAR,
  visit_count INTEGER DEFAULT 0 NOT NULL, typed_count INTEGER DEFAULT 0 NOT NULL,
  last_visit_time INTEGER NOT NULL, hidden INTEGER DEFAULT 0 NOT NULL);
CREATE TABLE visits (id INTEGER PRIMARY KEY, url INTEGER NOT NULL, visit_time INTEGER NOT NULL,
  from_visit INTEGER, transition INTEGER DEFAULT 0 NOT NULL, segment_id INTEGER,
  visit_duration INTEGER DEFAULT 0 NOT NULL);
CREATE TABLE downloads (id INTEGER PRIMARY KEY, guid VARCHAR NOT NULL,
  current_path LONGVARCHAR NOT NULL, target_path LONGVARCHAR NOT NULL, start_time INTEGER NOT NULL,
  received_bytes INTEGER NOT NULL, total_bytes INTEGER NOT NULL, state INTEGER NOT NULL,
  danger_type INTEGER NOT NULL, interrupt_reason INTEGER NOT NULL, end_time INTEGER NOT NULL,
  opened INTEGER NOT NULL, referrer VARCHAR NOT NULL, site_url VARCHAR NOT NULL,
  tab_url VARCHAR NOT NULL, tab_referrer_url VARCHAR NOT NULL, mime_type VARCHAR(255) NOT NULL);
CREATE TABLE downloads_url_chains (id INTEGER NOT NULL, chain_index INTEGER NOT NULL,
  url LONGVARCHAR NOT NULL, PRIMARY KEY (id, chain_index));
"""

FIREFOX_SCHEMA = """
CREATE TABLE moz_places (id INTEGER PRIMARY KEY, url LONGVARCHAR, title LONGVARCHAR,
  rev_host LONGVARCHAR, visit_count INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0 NOT NULL,
  typed INTEGER DEFAULT 0 NOT NULL, frecency INTEGER DEFAULT -1 NOT NULL,
  last_visit_date INTEGER, guid TEXT);
CREATE TABLE moz_historyvisits (id INTEGER PRIMARY KEY, from_visit INTEGER, place_id INTEGER,
  visit_date INTEGER, visit_type INTEGER, session INTEGER);
CREATE TABLE moz_anno_attributes (id INTEGER PRIMARY KEY, name VARCHAR(32) UNIQUE NOT NULL);
CREATE TABLE moz_annos (id INTEGER PRIMARY KEY, place_id INTEGER NOT NULL,
  anno_attribute_id INTEGER, content LONGVARCHAR, flags INTEGER DEFAULT 0,
  expiration INTEGER DEFAULT 0, type INTEGER DEFAULT 0, dateAdded INTEGER DEFAULT 0,
  lastModified INTEGER DEFAULT 0);
"""


def write_chromium(path: Path, events: list[Ev], downloads: list[DownloadSpec]) -> int:
    ids = _assign_ids(events)
    redirect_parents = {
        e.from_key
        for e in events
        if e.kind in ("server_redirect", "client_redirect") and e.from_key
    }
    path.unlink(missing_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(CHROMIUM_SCHEMA)
    url_ids: dict[str, int] = {}
    stats: dict[str, list] = {}
    rows = sorted((e for e in events if e.written), key=lambda e: ids[e.key])
    for e in rows:
        if e.url not in url_ids:
            url_ids[e.url] = len(url_ids) + 1
            stats[e.url] = [e.title, 0, 0, 0]
        s = stats[e.url]
        s[1] += 1
        s[2] += e.kind == "typed"
        s[3] = max(s[3], datetime_to_webkit(e.time))
        raw = _chromium_raw(e, e.key in redirect_parents)
        conn.execute(
            "INSERT INTO visits (id, url, visit_time, from_visit, transition, visit_duration) "
            "VALUES (?,?,?,?,?,?)",
            (ids[e.key], url_ids[e.url], datetime_to_webkit(e.time),
             ids[e.from_key] if e.from_key else 0, raw, 1_000_000 + ids[e.key] % 7 * 250_000),
        )  # fmt: skip
    for url, uid in url_ids.items():
        title, count, typed, last = stats[url]
        conn.execute(
            "INSERT INTO urls (id, url, title, visit_count, typed_count, last_visit_time) "
            "VALUES (?,?,?,?,?,?)",
            (uid, url, title, count, typed, last),
        )
    for n, d in enumerate(sorted(downloads, key=lambda d: d.start), start=1):
        target = f"/home/analyst/Downloads/{d.filename}"
        conn.execute(
            "INSERT INTO downloads VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (n, f"00000000-0000-4000-8000-{n:012d}", target, target, datetime_to_webkit(d.start),
             d.size, d.size, 1, 0, 0, datetime_to_webkit(d.start + timedelta(seconds=3)), 0,
             d.tab_url, d.tab_url, d.tab_url, d.referrer, d.mime),
        )  # fmt: skip
        for i, url in enumerate(d.chain_urls):
            conn.execute("INSERT INTO downloads_url_chains VALUES (?,?,?)", (n, i, url))
    conn.commit()
    conn.close()
    return len(rows)


def _rev_host(url: str) -> str:
    return ".".join(reversed(url.split("/")[2].split("."))) + "."


def write_firefox(path: Path, events: list[Ev]) -> int:
    ids = _assign_ids(events)
    path.unlink(missing_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(FIREFOX_SCHEMA)
    place_ids: dict[str, int] = {}
    stats: dict[str, list] = {}
    for e in sorted(events, key=lambda e: ids[e.key]):
        if e.url not in place_ids:
            place_ids[e.url] = len(place_ids) + 1
            stats[e.url] = [e.title, 0, 0, 0]
        s = stats[e.url]
        s[1] += 1
        s[2] += e.kind == "typed"
        s[3] = max(s[3], datetime_to_prtime(e.time))
        conn.execute(
            "INSERT INTO moz_historyvisits "
            "(id, from_visit, place_id, visit_date, visit_type, session) VALUES (?,?,?,?,?,0)",
            (ids[e.key], ids[e.from_key] if e.from_key else 0, place_ids[e.url],
             datetime_to_prtime(e.time), _FIREFOX_TYPE[e.kind]),
        )  # fmt: skip
    for url, pid in place_ids.items():
        title, count, typed, last = stats[url]
        conn.execute(
            "INSERT INTO moz_places "
            "(id, url, title, rev_host, visit_count, typed, last_visit_date, guid) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (pid, url, title, _rev_host(url), count, typed, last, f"guid{pid:08d}"),
        )
    conn.execute("INSERT INTO moz_anno_attributes VALUES (1, 'downloads/destinationFileURI')")
    conn.execute("INSERT INTO moz_anno_attributes VALUES (2, 'downloads/metaData')")
    for e in (e for e in events if e.kind == "download"):
        pid = place_ids[e.url]
        end = datetime_to_prtime(e.time + timedelta(seconds=4)) // 1000
        meta = json.dumps({"state": 1, "endTime": end, "fileSize": e.size}, sort_keys=True)
        conn.execute("INSERT INTO moz_annos (place_id, anno_attribute_id, content) VALUES (?,1,?)",
                     (pid, e.dest))  # fmt: skip
        conn.execute("INSERT INTO moz_annos (place_id, anno_attribute_id, content) VALUES (?,2,?)",
                     (pid, meta))  # fmt: skip
    conn.commit()
    conn.close()
    return len(events)


def generate(out_dir: Path, seed: int = SEED, target_visits: int = TARGET_VISITS) -> dict:
    """Write both profiles under ``out_dir`` and return (and save) the ground truth."""
    out_dir = Path(out_dir)
    rng = random.Random(seed)
    chromium_dir = out_dir / CHROMIUM_PROFILE
    firefox_dir = out_dir / FIREFOX_PROFILE
    chromium_dir.mkdir(parents=True, exist_ok=True)
    firefox_dir.mkdir(parents=True, exist_ok=True)

    c_planted, c_downloads, c_truth = _chromium_planted()
    f_planted, f_truth = _firefox_planted()
    c_background = _background(
        rng, target_visits - sum(e.written for e in c_planted), "c", allow_back=True
    )
    f_background = _background(rng, target_visits - len(f_planted), "f", allow_back=False)
    c_count = write_chromium(chromium_dir / "History", c_background + c_planted, c_downloads)
    f_count = write_firefox(firefox_dir / "places.sqlite", f_background + f_planted)

    truth = {
        "seed": seed,
        "profiles": {
            CHROMIUM_PROFILE: {"browser": "chromium", "visits": c_count},
            FIREFOX_PROFILE: {"browser": "firefox", "visits": f_count},
        },
        "scenarios": [dict(s, profile=CHROMIUM_PROFILE) for s in c_truth]
        + [dict(s, profile=FIREFOX_PROFILE) for s in f_truth],
    }
    truth["scenarios"].sort(key=lambda s: s["scenario"])
    (out_dir / "ground_truth.json").write_text(
        json.dumps(truth, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return truth
