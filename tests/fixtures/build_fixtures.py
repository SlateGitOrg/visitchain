"""Rebuild the hand-written fixture databases: python tests/fixtures/build_fixtures.py

Every value is chosen so the expected chains in the tests can be worked out on paper. B is the
WebKit time of 2026-03-14T09:30:05.25Z and P the same instant as PRTime.
"""

import sqlite3
from pathlib import Path

from visitchain.synth import CHROMIUM_SCHEMA, FIREFOX_SCHEMA

ROOT = Path(__file__).parent / "collection"
B = 13_417_954_205_250_000
P = 1_773_480_605_250_000
S = 1_000_000  # one second in microseconds

LINK_BOTH = 805_306_368  # 0x30000000: link, chain_start | chain_end
TYPED_BOTH = 805_306_369  # 0x30000001: typed, chain_start | chain_end
BOOKMARK_BOTH = 805_306_370  # 0x30000002: auto_bookmark, chain_start | chain_end
TYPED_SERVER = 2_147_483_649  # 0x80000001: typed + server_redirect

CHROMIUM_URLS = {
    1: "https://news.example/",
    2: "https://news.example/story",
    3: "https://x.example/a",
    4: "https://x.example/b",
    5: "https://mirror.example/landing",
    6: "https://forum.example/thread",
    7: "https://news.example/story?r=1",
}
# id, url id, time, from_visit, transition
CHROMIUM_VISITS = [
    (1, 1, B, 0, TYPED_BOTH),
    (2, 2, B + 5 * S, 1, LINK_BOTH),
    (3, 3, B + 60 * S, 4, LINK_BOTH),
    (4, 4, B + 61 * S, 3, LINK_BOTH),
    (5, 5, B + 120 * S, 99, LINK_BOTH),
    (6, 6, B - 3600 * S, 0, BOOKMARK_BOTH),
    (7, 7, B + 200 * S, 2, TYPED_SERVER),
]
# id, target, start, tab_url, tab_referrer_url, chain url
CHROMIUM_DOWNLOADS = [
    (1, "/dl/report.pdf", B + 10 * S, CHROMIUM_URLS[2], "", "https://news.example/files/report.pdf"),
    (2, "/dl/loop.bin", B + 70 * S, CHROMIUM_URLS[3], "", "https://x.example/files/loop.bin"),
    (3, "/dl/tool.exe", B + 130 * S, CHROMIUM_URLS[5], CHROMIUM_URLS[6],
     "https://mirror.example/files/tool.exe"),
]  # fmt: skip


def build_chromium() -> None:
    path = ROOT / "chromium-fixture" / "History"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(CHROMIUM_SCHEMA)
    for uid, url in CHROMIUM_URLS.items():
        conn.execute("INSERT INTO urls (id, url, title, last_visit_time) VALUES (?,?,?,0)",
                     (uid, url, f"title {uid}"))  # fmt: skip
    for vid, uid, when, parent, transition in CHROMIUM_VISITS:
        conn.execute(
            "INSERT INTO visits (id, url, visit_time, from_visit, transition) VALUES (?,?,?,?,?)",
            (vid, uid, when, parent, transition),
        )
    for did, target, start, tab, tab_ref, chain_url in CHROMIUM_DOWNLOADS:
        conn.execute(
            "INSERT INTO downloads VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (did, f"guid-{did}", target, target, start, 1000, 1000, 1, 0, 0, start + S, 0,
             tab, tab, tab, tab_ref, "application/octet-stream"),
        )  # fmt: skip
        conn.execute("INSERT INTO downloads_url_chains VALUES (?,0,?)", (did, chain_url))
    conn.commit()
    conn.close()


FIREFOX_PLACES = {
    1: "https://www.bing.com/search?q=editor",
    2: "https://ads.example/click?id=1",
    3: "https://editor-sqware.example/",
    4: "https://editor-sqware.example/setup.exe",
}
# id, place, time, from_visit, type
FIREFOX_VISITS = [
    (1, 1, P, 0, 2),
    (2, 2, P + 3 * S, 1, 1),
    (3, 3, P + 4 * S, 2, 6),
    (4, 4, P + 5 * S, 3, 7),
]


def build_firefox() -> None:
    path = ROOT / "firefox-fixture" / "places.sqlite"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(FIREFOX_SCHEMA)
    for pid, url in FIREFOX_PLACES.items():
        conn.execute(
            "INSERT INTO moz_places (id, url, title) VALUES (?,?,?)", (pid, url, f"t{pid}")
        )
    for vid, pid, when, parent, vtype in FIREFOX_VISITS:
        conn.execute(
            "INSERT INTO moz_historyvisits (id, from_visit, place_id, visit_date, visit_type, "
            "session) VALUES (?,?,?,?,?,0)",
            (vid, parent, pid, when, vtype),
        )
    conn.execute("INSERT INTO moz_anno_attributes VALUES (1, 'downloads/destinationFileURI')")
    conn.execute("INSERT INTO moz_anno_attributes VALUES (2, 'downloads/metaData')")
    conn.execute(
        "INSERT INTO moz_annos (place_id, anno_attribute_id, content) VALUES (4, 1, ?)",
        ("file:///C:/Downloads/setup.exe",),
    )
    conn.execute(
        "INSERT INTO moz_annos (place_id, anno_attribute_id, content) VALUES (4, 2, ?)",
        ('{"state":1,"endTime":1773480615250,"fileSize":2048}',),
    )
    conn.commit()
    conn.close()


if __name__ == "__main__":
    build_chromium()
    build_firefox()
