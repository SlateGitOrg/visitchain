import shutil
import sqlite3

import pytest
from conftest import file_hashes

from visitchain.chromium import read_chromium
from visitchain.collection import discover, load_collection
from visitchain.firefox import read_firefox
from visitchain.model import HistoryError
from visitchain.time import format_utc

CHROMIUM = "chromium-fixture/History"
FIREFOX = "firefox-fixture/places.sqlite"


def test_chromium_visits_decode_times_and_transitions(fixtures):
    profile = read_chromium(fixtures / CHROMIUM, "c")
    assert sorted(profile.visits) == [1, 2, 3, 4, 5, 6, 7]
    assert format_utc(profile.visits[1].time) == "2026-03-14T09:30:05.250000Z"
    assert format_utc(profile.visits[2].time) == "2026-03-14T09:30:10.250000Z"
    assert format_utc(profile.visits[6].time) == "2026-03-14T08:30:05.250000Z"
    assert profile.visits[1].transition.kind == "typed"
    assert profile.visits[6].transition.kind == "bookmark"
    assert profile.visits[7].transition.kind == "server_redirect"
    assert profile.visits[3].from_visit == 4


def test_chromium_downloads_resolve_their_page_visit(fixtures):
    profile = read_chromium(fixtures / CHROMIUM, "c")
    by_id = {d.id: d for d in profile.downloads}
    assert by_id[1].filename == "report.pdf"
    assert by_id[1].url_chain == ("https://news.example/files/report.pdf",)
    assert (by_id[1].anchor_visit_id, by_id[1].anchor_via) == (2, "tab_url")
    assert by_id[3].referrer == "https://forum.example/thread"
    assert by_id[3].state == "complete"


def test_chromium_download_without_page_visit_has_no_anchor(tmp_path, fixtures):
    work = tmp_path / "History"
    shutil.copyfile(fixtures / CHROMIUM, work)
    conn = sqlite3.connect(work)
    conn.execute("UPDATE downloads SET tab_url = 'https://never-visited.example/' WHERE id = 1")
    conn.commit()
    conn.close()
    profile = read_chromium(work, "c")
    first = next(d for d in profile.downloads if d.id == 1)
    assert first.anchor_visit_id is None


def test_firefox_visits_and_download_annotations(fixtures):
    profile = read_firefox(fixtures / FIREFOX, "f")
    assert [v.transition.core for v in profile.visits.values()] == [
        "typed",
        "link",
        "redirect_temporary",
        "download",
    ]
    (download,) = profile.downloads
    assert download.id == 4
    assert download.filename == "setup.exe"
    assert download.total_bytes == 2048
    assert format_utc(download.end) == "2026-03-14T09:30:15.250000Z"
    assert download.anchor_visit_id == 3


def test_readers_never_modify_the_source_files(fixtures, tmp_path):
    work = tmp_path / "collection"
    shutil.copytree(fixtures, work)
    before = file_hashes(work)
    load_collection(work)
    assert file_hashes(work) == before
    assert sorted(p.name for p in work.rglob("*") if p.is_file()) == ["History", "places.sqlite"]


def test_wal_file_is_read_from_the_copy(tmp_path, fixtures):
    src = tmp_path / "wal" / "History"
    src.parent.mkdir()
    shutil.copyfile(fixtures / CHROMIUM, src)
    conn = sqlite3.connect(src)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        "INSERT INTO urls (id, url, title, last_visit_time) "
        "VALUES (50, 'https://w.example/', 't', 0)"
    )
    conn.execute(
        "INSERT INTO visits (id, url, visit_time, from_visit, transition) "
        "VALUES (50, 50, 13417954205250000, 0, 805306369)"
    )
    conn.commit()
    wal = src.with_name("History-wal")
    assert wal.exists()
    staged = tmp_path / "staged"
    staged.mkdir()
    shutil.copyfile(src, staged / "History")
    shutil.copyfile(wal, staged / "History-wal")
    conn.close()
    assert 50 in read_chromium(staged / "History", "c").visits


def test_discover_finds_both_browsers_in_sorted_order(fixtures):
    found = discover(fixtures)
    assert [(n, b) for n, b, _ in found] == [
        ("chromium-fixture", "chromium"),
        ("firefox-fixture", "firefox"),
    ]


def test_discover_accepts_a_single_database_file(fixtures):
    assert discover(fixtures / FIREFOX)[0][1] == "firefox"


def test_empty_directory_is_an_error(tmp_path):
    with pytest.raises(HistoryError, match="no Chromium History"):
        discover(tmp_path)


def test_non_sqlite_file_is_a_clear_error(tmp_path):
    bogus = tmp_path / "History"
    bogus.write_text("not a database" * 20)
    with pytest.raises(HistoryError, match="History"):
        read_chromium(bogus, "c")


def test_wrong_browser_schema_is_rejected(fixtures):
    with pytest.raises(HistoryError, match="not a Chromium"):
        read_chromium(fixtures / FIREFOX, "c")


def test_firefox_unreadable_visit_is_recorded_as_skipped_with_a_warning(tmp_path, fixtures):
    work = tmp_path / "places.sqlite"
    shutil.copyfile(fixtures / FIREFOX, work)
    conn = sqlite3.connect(work)
    conn.execute("UPDATE moz_historyvisits SET visit_date = 'garbage' WHERE id = 2")
    conn.commit()
    conn.close()
    profile = read_firefox(work, "f")
    assert 2 not in profile.visits
    assert profile.skipped_visits == {2: "unreadable visit_date"}
    assert profile.warnings == ["visit 2: unreadable visit_date, skipped"]


def test_committed_fixtures_match_the_build_script(tmp_path, monkeypatch, fixtures):
    import importlib.util
    import sqlite3

    spec = importlib.util.spec_from_file_location(
        "build_fixtures", fixtures.parent / "build_fixtures.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    module.build_chromium()
    module.build_firefox()

    def dump(path):
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            return list(conn.iterdump())
        finally:
            conn.close()

    for rel in ("chromium-fixture/History", "firefox-fixture/places.sqlite"):
        assert dump(tmp_path / rel) == dump(fixtures / rel), rel
