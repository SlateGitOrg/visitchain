import json
from datetime import timedelta

import pytest

from visitchain.chain import build_chains
from visitchain.collection import load_collection
from visitchain.synth import (
    BACKFORWARD_FILE,
    BENIGN_FILE,
    CHROMIUM_PROFILE,
    FIREFOX_PROFILE,
    FORUM_URL,
    INVOICE_FILE,
    MSI_FILE,
    TRUNCATED_FILE,
    generate,
)


@pytest.fixture(scope="module")
def profiles(synth_dir):
    return load_collection(synth_dir)


@pytest.fixture(scope="module")
def chains(profiles):
    return {c.download.filename: c for c in build_chains(profiles)}


@pytest.fixture(scope="module")
def stitched(profiles):
    return {c.download.filename: c for c in build_chains(profiles, stitch_referrer=True)}


def test_two_profiles_of_about_three_thousand_visits_over_seven_days(profiles):
    assert [p.name for p in profiles] == [CHROMIUM_PROFILE, FIREFOX_PROFILE]
    for profile in profiles:
        assert 2_990 <= len(profile.visits) <= 3_010
        times = [v.time for v in profile.visits.values()]
        assert max(times) - min(times) <= timedelta(days=7)
        assert max(times) - min(times) >= timedelta(days=6)


def test_five_planted_downloads_and_nothing_else(chains):
    assert sorted(chains) == sorted(
        [INVOICE_FILE, MSI_FILE, TRUNCATED_FILE, BENIGN_FILE, BACKFORWARD_FILE]
    )


def test_scenario_1_mail_link_to_invoice_download(chains, truth):
    chain = chains[INVOICE_FILE]
    planted = next(s for s in truth["scenarios"] if s["scenario"] == 1)
    assert [s.visit.url for s in chain.steps] == planted["steps"]
    assert len(chain.steps) == 4
    assert chain.root_class == "external application"
    assert (chain.server_redirects, chain.client_redirects) == (2, 1)
    assert [s.visit.transition.kind for s in chain.steps] == [
        "link",
        "server_redirect",
        "server_redirect",
        "client_redirect",
    ]
    assert "chain_start" in chain.steps[0].visit.transition.qualifiers
    assert chain.download.anchor_via == "tab_url"


def test_scenario_2_search_to_typosquat_with_temporary_redirect(chains, truth):
    chain = chains[MSI_FILE]
    planted = next(s for s in truth["scenarios"] if s["scenario"] == 2)
    assert chain.root_class == "search"
    assert [s.visit.url for s in chain.steps] == planted["steps"]
    assert any(planted["typosquat_host"] in s.visit.url for s in chain.steps)
    last = chain.steps[-1].visit
    assert last.transition.raw == 6
    assert last.transition.kind == "server_redirect"
    assert chain.browser == "firefox"


def test_scenario_3_purged_visit_truncates_and_stitching_adds_one_hop(chains, stitched, truth):
    planted = next(s for s in truth["scenarios"] if s["scenario"] == 3)
    plain, bridged = chains[TRUNCATED_FILE], stitched[TRUNCATED_FILE]
    assert plain.root_class == "truncated"
    assert plain.missing_visit_id is not None
    assert [s.visit.url for s in plain.steps] == planted["steps"]
    assert len(bridged.steps) == len(plain.steps) + 1
    assert bridged.steps[0].visit.url == FORUM_URL == planted["stitched_extra_hop"]
    assert [s.link for s in bridged.steps] == ["start", "inferred", "from_visit"]
    assert bridged.root_inferred
    assert bridged.root_class == planted["stitched_root_class"]


def test_scenario_4_typed_url_benign_download(chains):
    chain = chains[BENIGN_FILE]
    assert chain.root_class == "typed"
    assert len(chain.steps) == 1


def test_scenario_5_back_forward_page(chains):
    chain = chains[BACKFORWARD_FILE]
    assert chain.root_class == "typed"
    assert [s.visit.transition.kind for s in chain.steps] == ["typed", "back_forward"]
    assert "forward_back" in chain.steps[-1].visit.transition.qualifiers


def test_every_scenario_matches_the_ground_truth(chains, truth):
    for planted in truth["scenarios"]:
        assert chains[planted["download"]].root_class == planted["root_class"]
        assert chains[planted["download"]].profile == planted["profile"]


@pytest.mark.parametrize("stitch", [False, True])
def test_every_chain_is_acyclic_and_time_ordered(profiles, stitch):
    for chain in build_chains(profiles, stitch_referrer=stitch):
        ids = [s.visit.id for s in chain.steps]
        assert len(ids) == len(set(ids))
        times = [s.visit.time for s in chain.steps] + [chain.download.start]
        assert times == sorted(times)
        assert chain.issues == []
        assert chain.root_class != "cycle"


def test_every_from_visit_points_to_an_earlier_visit_or_a_purged_one(profiles):
    for profile in profiles:
        purged = 0
        for visit in profile.visits.values():
            if visit.from_visit == 0:
                continue
            parent = profile.visits.get(visit.from_visit)
            if parent is None:
                purged += 1
            else:
                assert parent.time <= visit.time
                assert parent.id < visit.id
        assert purged == (1 if profile.browser == "chromium" else 0)


def test_generation_is_deterministic(tmp_path, synth_dir, truth):
    again = tmp_path / "again"
    assert generate(again) == truth
    a, b = load_collection(synth_dir), load_collection(again)
    for pa, pb in zip(a, b, strict=True):
        assert pa.visits == pb.visits
        assert pa.downloads == pb.downloads


def test_a_different_seed_changes_the_background_but_keeps_the_scenarios(tmp_path, profiles):
    other = tmp_path / "other"
    generate(other, seed=7)
    chains = {c.download.filename: c for c in build_chains(load_collection(other))}
    assert chains[INVOICE_FILE].root_class == "external application"
    assert chains[MSI_FILE].root_class == "search"
    first = [v.url for v in list(profiles[0].visits.values())[:50]]
    second = [v.url for v in list(load_collection(other)[0].visits.values())[:50]]
    assert first != second


def test_ground_truth_file_is_valid_json_with_the_seed(synth_dir):
    saved = json.loads((synth_dir / "ground_truth.json").read_text(encoding="utf-8"))
    assert saved["seed"] == 137
    assert sorted(s["scenario"] for s in saved["scenarios"]) == [1, 2, 3, 4, 5]
