import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys

from conftest import file_hashes

from visitchain.cli import main
from visitchain.synth import CHROMIUM_PROFILE, FIREFOX_PROFILE, INVOICE_FILE

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def run(capsys, *argv):
    code = main([str(a) for a in argv])
    out = capsys.readouterr()
    return code, ANSI.sub("", out.out), ANSI.sub("", out.err)


def squash(text):
    return re.sub(r"\s+", " ", text)


def test_downloads_lists_every_download_with_its_root(capsys, synth_dir):
    code, out, _ = run(capsys, "downloads", synth_dir)
    assert code == 0
    flat = squash(out)
    assert (
        f"{CHROMIUM_PROFILE}:4 2026-03-12T09:41:18.000000Z external application 4 {INVOICE_FILE}"
        in flat
    )
    assert "truncated 2 cadtool_setup.exe" in flat
    assert "search 4 setup.msi" in flat


def test_downloads_json_is_machine_readable(capsys, synth_dir):
    code, out, _ = run(capsys, "downloads", synth_dir, "--json")
    payload = json.loads(out)
    rows = payload["downloads"]
    assert code == 0
    assert payload["warnings"] == []
    assert len(rows) == 5
    assert {r["root_class"] for r in rows} == {
        "external application",
        "search",
        "truncated",
        "typed",
    }


def test_trace_by_file_name_prints_hops_with_utc_times_and_transitions(capsys, synth_dir):
    code, out, _ = run(capsys, "trace", synth_dir, INVOICE_FILE)
    flat = squash(out)
    assert code == 0
    assert "root: external application" in flat
    assert "redirects: 2 server, 1 client" in flat
    assert "1. 2026-03-12T09:41:02.000000Z" in flat
    assert "client_redirect [link] (chain_end)" in flat
    assert "https://lnk.example/3fQ9a" in out
    assert "download 4 invoice_0423.zip" in flat


def test_trace_by_profile_and_id_matches_trace_by_file_name(capsys, synth_dir):
    _, by_name, _ = run(capsys, "trace", synth_dir, INVOICE_FILE)
    _, by_key, _ = run(capsys, "trace", synth_dir, f"{CHROMIUM_PROFILE}:4")
    assert by_name == by_key


def test_trace_json_carries_decoded_transitions(capsys, synth_dir):
    _, out, _ = run(capsys, "trace", synth_dir, INVOICE_FILE, "--json")
    data = json.loads(out)
    assert data["root_class"] == "external application"
    assert [s["transition"]["kind"] for s in data["steps"]][1:3] == ["server_redirect"] * 2
    assert data["steps"][0]["transition"]["qualifiers"] == ["chain_start"]


def test_stitch_flag_changes_the_trace_and_labels_the_hop(capsys, synth_dir):
    _, plain, _ = run(capsys, "trace", synth_dir, "cadtool_setup.exe")
    _, bridged, _ = run(capsys, "trace", synth_dir, "cadtool_setup.exe", "--stitch-referrer")
    assert "root: truncated" in squash(plain)
    assert "root: bookmark (inferred)" in squash(bridged)
    assert "inferred from the referrer URL" in bridged


def test_bare_id_shared_by_two_profiles_is_ambiguous(capsys, fixtures, tmp_path):
    work = tmp_path / "twins"
    shutil.copytree(fixtures / "chromium-fixture", work / "chromium-a")
    shutil.copytree(fixtures / "chromium-fixture", work / "chromium-b")
    code, out, err = run(capsys, "trace", work, "1")
    assert (code, out) == (2, "")
    assert "ambiguous" in err
    assert "chromium-a:1, chromium-b:1" in err
    code, out, _ = run(capsys, "trace", work, "chromium-b:1")
    assert code == 0
    assert "Download chromium-b:1" in out


def test_unknown_download_is_a_usage_error(capsys, synth_dir):
    code, out, err = run(capsys, "trace", synth_dir, "nope.exe")
    assert (code, out) == (2, "")
    assert "no download matches" in err


def test_missing_collection_is_reported_not_raised(capsys, tmp_path):
    code, _, err = run(capsys, "downloads", tmp_path / "absent")
    assert code == 2
    assert "no such file or directory" in err


def test_timeline_merges_profiles_in_utc_sorted_order(capsys, synth_dir):
    code, out, _ = run(
        capsys,
        "timeline",
        synth_dir,
        "--around",
        "2026-03-11T15:30:00Z",
        "--minutes",
        "1",
        "--json",
    )
    events = json.loads(out)["events"]
    assert code == 0
    keys = [(e["time"], e["profile"], e["id"]) for e in events]
    assert keys == sorted(keys)
    assert FIREFOX_PROFILE in {e["profile"] for e in events}
    assert any(e["url"].endswith("setup.msi") for e in events)


def test_timeline_window_includes_both_profiles_and_downloads(capsys, synth_dir):
    _, out, _ = run(
        capsys,
        "timeline",
        synth_dir,
        "--around",
        "2026-03-12T09:41:10Z",
        "--minutes",
        "1",
        "--json",
    )
    events = json.loads(out)["events"]
    assert [e["kind"] for e in events if e["profile"] == CHROMIUM_PROFILE].count("download") == 1
    assert sum(e["detail"] == "server_redirect" for e in events) >= 2


def test_timeline_is_stable_across_runs(capsys, synth_dir):
    args = ("timeline", synth_dir, "--around", "2026-03-10T12:00:00Z", "--minutes", "240")
    _, first, _ = run(capsys, *args)
    _, second, _ = run(capsys, *args)
    assert first == second
    assert first.count("\n") > 10


def test_timeline_is_stable_across_hash_seeds(synth_dir):
    cmd = [sys.executable, "-m", "visitchain.cli", "timeline", str(synth_dir)]
    cmd += ["--around", "2026-03-10T12:00:00Z", "--minutes", "240"]
    outputs = []
    for seed in ("1", "2", "3"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        done = subprocess.run(cmd, env=env, capture_output=True, text=True, check=True)
        outputs.append(done.stdout)
    assert outputs[0].count("\n") > 10
    assert outputs[0] == outputs[1] == outputs[2]


def test_timeline_accepts_a_zone_offset(capsys, synth_dir):
    _, utc, _ = run(
        capsys, "timeline", synth_dir, "--around", "2026-03-12T09:41:10Z", "--minutes", "1"
    )
    _, offset, _ = run(
        capsys, "timeline", synth_dir, "--around", "2026-03-12T11:41:10+02:00", "--minutes", "1"
    )
    assert utc == offset


def test_commands_never_change_the_source_databases(capsys, tmp_path, synth_dir):
    work = tmp_path / "evidence"
    shutil.copytree(synth_dir, work)
    before = file_hashes(work)
    for argv in (
        ("downloads", work),
        ("downloads", work, "--stitch-referrer", "--json"),
        ("trace", work, INVOICE_FILE),
        ("timeline", work, "--around", "2026-03-12T09:41:10Z", "--minutes", "5"),
    ):
        assert run(capsys, *argv)[0] == 0
    assert file_hashes(work) == before


def test_demo_prints_the_invoice_trace(capsys):
    code, out, _ = run(capsys, "demo")
    flat = squash(out)
    assert code == 0
    assert "Generated 6000 visits in 2 profiles (seed 137)." in flat
    assert "root: external application" in flat
    assert "root: bookmark (inferred)" in flat


def _damaged_copy(fixtures, tmp_path):
    """Fixture collection with visit 1 unreadable and download 2 unreadable (Chromium)."""
    work = tmp_path / "damaged"
    shutil.copytree(fixtures, work)
    conn = sqlite3.connect(work / "chromium-fixture" / "History")
    conn.execute("UPDATE visits SET visit_time = 'garbage' WHERE id = 1")
    conn.execute("UPDATE downloads SET start_time = 'garbage' WHERE id = 2")
    conn.commit()
    conn.close()
    return work


def test_skipped_records_are_surfaced_in_text_output(capsys, fixtures, tmp_path):
    work = _damaged_copy(fixtures, tmp_path)
    _, out, _ = run(capsys, "downloads", work)
    flat = squash(out)
    assert "Warnings (2)" in flat
    assert "chromium-fixture: visit 1: unreadable visit_time, skipped" in flat
    assert "chromium-fixture: download 2: unreadable time, skipped" in flat
    assert "chromium-fixture:2 " not in flat  # the skipped download is not listed as a chain


def test_skipped_records_are_surfaced_in_json_output(capsys, fixtures, tmp_path):
    work = _damaged_copy(fixtures, tmp_path)
    _, out, _ = run(capsys, "downloads", work, "--json")
    messages = [w["message"] for w in json.loads(out)["warnings"]]
    assert messages == [
        "visit 1: unreadable visit_time, skipped",
        "download 2: unreadable time, skipped",
    ]
    _, out, _ = run(capsys, "trace", work, "chromium-fixture:1", "--json")
    assert len(json.loads(out)["warnings"]) == 2
    _, out, _ = run(
        capsys, "timeline", work, "--around", "2026-03-14T09:30:05Z", "--minutes", "5", "--json"
    )
    assert len(json.loads(out)["warnings"]) == 2


def test_child_of_an_unreadable_visit_is_not_called_truncated(capsys, fixtures, tmp_path):
    work = _damaged_copy(fixtures, tmp_path)
    _, out, _ = run(capsys, "trace", work, "chromium-fixture:1")
    flat = squash(out)
    assert "root: unreadable" in flat
    assert "could not be read (unreadable visit_time)" in flat
    assert "purged" not in flat
    assert "Warnings (2)" in flat
    _, out, _ = run(capsys, "trace", work, "chromium-fixture:1", "--stitch-referrer", "--json")
    data = json.loads(out)
    assert data["root_class"] == "unreadable"
    assert data["missing_visit_id"] == 1
    assert data["root_inferred"] is False


def test_clean_collection_prints_no_warning_footer(capsys, synth_dir):
    for argv in (("downloads", synth_dir), ("trace", synth_dir, INVOICE_FILE)):
        assert "Warnings" not in run(capsys, *argv)[1]


def _revisited_copy(fixtures, tmp_path):
    """Visit 8 is an earlier, unrelated visit of the URL that download 1 was started from."""
    work = tmp_path / "revisit"
    shutil.copytree(fixtures, work)
    conn = sqlite3.connect(work / "chromium-fixture" / "History")
    conn.execute(
        "INSERT INTO visits (id, url, visit_time, from_visit, transition) "
        "VALUES (8, 2, 13417954205250000 + 2000000, 0, 805306369)"
    )
    conn.commit()
    conn.close()
    return work


def test_multi_visit_tab_url_is_reported_as_ambiguous(capsys, fixtures, tmp_path):
    work = _revisited_copy(fixtures, tmp_path)
    _, out, _ = run(capsys, "trace", work, "chromium-fixture:1")
    flat = squash(out)
    assert "root: typed" in flat
    assert "page found by tab_url; ambiguous, 2 candidate visits" in flat
    assert "ambiguous start: tab_url was visited 2 times before the download" in flat
    assert "the latest (visit 2) was used" in flat
    assert "(8)" in flat
    _, out, _ = run(capsys, "trace", work, "chromium-fixture:1", "--json")
    data = json.loads(out)
    assert data["download"]["anchor_candidates"] == [8, 2]


def test_single_visit_tab_url_carries_no_ambiguity_note(capsys, fixtures):
    _, out, _ = run(capsys, "trace", fixtures, "chromium-fixture:1")
    flat = squash(out)
    assert "ambiguous" not in flat
    assert "(page found by tab_url)" in flat
