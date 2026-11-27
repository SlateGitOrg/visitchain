import json
import re
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from visitchain.chain import (
    ChainConfig,
    build_chain,
    build_chains,
    check_chain,
    classify_root,
    load_config,
)
from visitchain.collection import load_collection
from visitchain.model import Download, HistoryError, ProfileData, Visit
from visitchain.transitions import decode_chromium, decode_firefox


@pytest.fixture
def chains(fixtures):
    return {c.key: c for c in build_chains(load_collection(fixtures))}


@pytest.fixture
def stitched(fixtures):
    return {c.key: c for c in build_chains(load_collection(fixtures), stitch_referrer=True)}


def test_typed_root_chain_walks_back_to_the_typed_visit(chains):
    chain = chains["chromium-fixture:1"]
    assert [s.visit.id for s in chain.steps] == [1, 2]
    assert [s.link for s in chain.steps] == ["start", "from_visit"]
    assert chain.root_class == "typed"
    assert chain.issues == []


def test_cycle_is_reported_and_never_looped(chains):
    chain = chains["chromium-fixture:2"]
    assert chain.root_class == "cycle"
    assert chain.cycle_visit_ids == (3, 4)
    assert len(chain.steps) == 2
    assert "cycle" in chain.notes[0]


def test_purged_from_visit_marks_chain_truncated(chains):
    chain = chains["chromium-fixture:3"]
    assert chain.root_class == "truncated"
    assert chain.missing_visit_id == 99
    assert [s.visit.id for s in chain.steps] == [5]
    assert not chain.root_inferred


def test_stitching_adds_exactly_one_inferred_hop(stitched):
    chain = stitched["chromium-fixture:3"]
    assert [s.visit.id for s in chain.steps] == [6, 5]
    assert [s.link for s in chain.steps] == ["start", "inferred"]
    assert chain.root_class == "bookmark"
    assert chain.root_inferred
    assert chain.missing_visit_id is None


def test_stitching_leaves_other_chains_unchanged(chains, stitched):
    for key in ("chromium-fixture:1", "chromium-fixture:2", "firefox-fixture:4"):
        assert [s.visit.id for s in stitched[key].steps] == [s.visit.id for s in chains[key].steps]
        assert stitched[key].root_class == chains[key].root_class


def test_stitching_needs_the_referrer_visit_to_exist(fixtures):
    profiles = load_collection(fixtures)
    chromium = profiles[0]
    del chromium.visits[6]
    chromium.__dict__.pop("visits_by_url", None)
    chain = next(
        c
        for c in build_chains(profiles, stitch_referrer=True)
        if c.key.endswith(":3") and c.profile == "chromium-fixture"
    )
    assert chain.root_class == "truncated"
    assert not chain.stitched


def test_firefox_chain_is_search_rooted_with_a_temporary_redirect(chains):
    chain = chains["firefox-fixture:4"]
    assert chain.root_class == "search"
    assert [s.visit.transition.kind for s in chain.steps] == ["typed", "link", "server_redirect"]
    assert chain.server_redirects == 1
    assert chain.client_redirects == 0


def test_chains_are_sorted_by_profile_and_download_id(chains):
    assert list(chains) == [
        "chromium-fixture:1",
        "chromium-fixture:2",
        "chromium-fixture:3",
        "firefox-fixture:4",
    ]


def _visit(vid, url, parent, raw, minute=0, firefox=False):
    decode = decode_firefox if firefox else decode_chromium
    when = datetime(2026, 3, 1, tzinfo=UTC) + timedelta(minutes=minute)
    return Visit(vid, url, "", when, parent, decode(raw))


def _profile(visits, browser="chromium"):
    p = ProfileData("p", browser, None)  # type: ignore[arg-type]
    p.visits = {v.id: v for v in visits}
    return p


def _download(anchor, referrer="", minute=99):
    when = datetime(2026, 3, 1, tzinfo=UTC) + timedelta(minutes=minute)
    return Download(1, "f.bin", "/f.bin", "https://d.example/f.bin", (), when, None, None,
                    "complete", "", referrer, anchor, "tab_url")  # fmt: skip


@pytest.mark.parametrize(
    ("visit", "browser", "referrer", "expected"),
    [
        (_visit(1, "https://a.example/", 0, 0x30000001), "chromium", "", "typed"),
        (_visit(1, "https://a.example/", 0, 0x30000002), "chromium", "", "bookmark"),
        (_visit(1, "https://a.example/", 0, 0x10000000), "chromium", "", "external application"),
        (
            _visit(1, "https://a.example/", 0, 0x10000000),
            "chromium",
            "https://r.example/",
            "unknown",
        ),
        (_visit(1, "https://a.example/", 0, 0x00000000), "chromium", "", "unknown"),
        (
            _visit(1, "https://a.example/", 0, 1, firefox=True),
            "firefox",
            "",
            "external application",
        ),
        (_visit(1, "https://a.example/", 0, 0x30000001), "chromium", "", "typed"),
        (_visit(1, "https://www.google.com/search?q=x", 0, 0x30000001), "chromium", "", "search"),
        (_visit(1, "https://a.example/", 0, 0x90000000), "chromium", "", "unknown"),
    ],
)
def test_root_classification(visit, browser, referrer, expected):
    assert classify_root(visit, browser, referrer, ChainConfig()) == expected


def test_download_without_a_page_visit_is_unknown_not_guessed():
    chain = build_chain(_profile([]), _download(None), ChainConfig())
    assert chain.root_class == "unknown"
    assert chain.steps == []
    assert "no page visit" in chain.notes[0]


def test_search_patterns_come_from_a_config_file(tmp_path):
    config_file = tmp_path / "patterns.json"
    config_file.write_text(json.dumps({"search_patterns": [r"^https://find\.example/q\?"]}))
    config = load_config(config_file)
    assert config.is_search("https://find.example/q?term=a")
    assert not config.is_search("https://www.google.com/search?q=a")
    visit = _visit(1, "https://find.example/q?term=a", 0, 0x30000001)
    assert classify_root(visit, "chromium", "", config) == "search"


@pytest.mark.parametrize("content", ["{not json", '{"search_patterns": "x"}', '["("]'])
def test_invalid_search_config_is_a_clear_error(tmp_path, content):
    config_file = tmp_path / "patterns.json"
    config_file.write_text(content)
    with pytest.raises(HistoryError, match="invalid search pattern config"):
        load_config(config_file)


def test_time_regression_is_reported_as_an_issue():
    visits = [_visit(1, "https://a.example/", 0, 0x30000001, minute=10),
              _visit(2, "https://b.example/", 1, 0x30000000, minute=5)]  # fmt: skip
    chain = build_chain(_profile(visits), _download(2), ChainConfig())
    assert chain.issues == ["time_regression_at_visit_2"]
    assert check_chain(chain) == chain.issues


def test_default_patterns_compile_and_match_common_engines():
    config = ChainConfig()
    for url in (
        "https://www.google.co.uk/search?q=x",
        "https://www.bing.com/search?q=x",
        "https://duckduckgo.com/?q=x",
        "https://search.yahoo.com/search?p=x",
    ):
        assert config.is_search(url), url
    assert not config.is_search("https://news.example.com/search-results-explained")
    assert isinstance(ChainConfig().search_patterns[0], re.Pattern)


@given(st.lists(st.integers(min_value=0, max_value=9), min_size=1, max_size=9), st.integers(1, 9))
def test_any_from_visit_graph_terminates_without_repeats(parents, anchor):
    visits = [
        _visit(i, f"https://h{i}.example/", p, 0x30000000, minute=i)
        for i, p in enumerate(parents, start=1)
    ]
    chain = build_chain(_profile(visits), _download(anchor), ChainConfig())
    ids = [s.visit.id for s in chain.steps]
    assert len(ids) == len(set(ids)) <= len(parents)
    assert chain.root_class in {"truncated", "cycle", "unknown", "typed", "external application"}
    if chain.root_class == "cycle":
        assert set(chain.cycle_visit_ids) <= set(ids)
