"""Walk each download back through from_visit links to a classified root."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .model import Download, HistoryError, ProfileData, Visit
from .transitions import BOOKMARK, CLIENT_REDIRECT, LINK, SERVER_REDIRECT, TYPED

ROOT_TYPED = "typed"
ROOT_BOOKMARK = "bookmark"
ROOT_EXTERNAL = "external application"
ROOT_SEARCH = "search"
ROOT_TRUNCATED = "truncated"
ROOT_CYCLE = "cycle"
ROOT_UNREADABLE = "unreadable"
ROOT_UNKNOWN = "unknown"

DEFAULT_SEARCH_PATTERNS = (
    r"^https?://([a-z0-9-]+\.)*google\.[a-z.]+/search\?",
    r"^https?://([a-z0-9-]+\.)*bing\.com/search\?",
    r"^https?://([a-z0-9-]+\.)*duckduckgo\.com/\?.*\bq=",
    r"^https?://([a-z0-9-]+\.)*search\.yahoo\.com/search",
    r"^https?://([a-z0-9-]+\.)*ecosia\.org/search\?",
)

_SUBFRAME_CORES = {"auto_subframe", "manual_subframe"}


@dataclass(frozen=True)
class ChainConfig:
    search_patterns: tuple[re.Pattern[str], ...] = tuple(
        re.compile(p, re.IGNORECASE) for p in DEFAULT_SEARCH_PATTERNS
    )

    def is_search(self, url: str) -> bool:
        return any(p.search(url) for p in self.search_patterns)


def load_config(path: Path) -> ChainConfig:
    """Read search-results URL patterns: a JSON list, or an object with ``search_patterns``."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = data.get("search_patterns")
        if not isinstance(data, list) or not all(isinstance(p, str) for p in data):
            raise ValueError("expected a list of regular expressions")
        return ChainConfig(tuple(re.compile(p, re.IGNORECASE) for p in data))
    except (OSError, ValueError, re.error) as exc:
        raise HistoryError(f"{path}: invalid search pattern config ({exc})") from exc


@dataclass(frozen=True)
class Step:
    """One page visit in a chain. ``link`` says how it connects to the previous step."""

    visit: Visit
    link: str  # "start" | "from_visit" | "inferred"


@dataclass
class Chain:
    profile: str
    browser: str
    download: Download
    steps: list[Step]
    root_class: str
    root_inferred: bool = False
    missing_visit_id: int | None = None
    cycle_visit_ids: tuple[int, ...] = ()
    notes: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.profile}:{self.download.id}"

    @property
    def server_redirects(self) -> int:
        return sum(s.visit.transition.kind == SERVER_REDIRECT for s in self.steps)

    @property
    def client_redirects(self) -> int:
        return sum(s.visit.transition.kind == CLIENT_REDIRECT for s in self.steps)

    @property
    def stitched(self) -> bool:
        return any(s.link == "inferred" for s in self.steps)


def classify_root(visit: Visit, browser: str, referrer: str, config: ChainConfig) -> str:
    """Classify a chain's first visit; only called when nothing earlier is known."""
    if config.is_search(visit.url):
        return ROOT_SEARCH
    kind = visit.transition.kind
    if kind == TYPED:
        return ROOT_TYPED
    if kind == BOOKMARK:
        return ROOT_BOOKMARK
    if kind == LINK:
        # Firefox keeps no chain-start flag; a from-less link is the start by construction.
        started = browser == "firefox" or "chain_start" in visit.transition.qualifiers
        if started and not referrer:
            return ROOT_EXTERNAL
    return ROOT_UNKNOWN


def _find_referrer_visit(profile: ProfileData, referrer: str, root: Visit, seen: set[int]):
    best = None
    for visit in profile.visits_by_url.get(referrer, ()):
        if visit.transition.core in _SUBFRAME_CORES or visit.id in seen:
            continue
        if visit.time <= root.time:
            best = visit  # list is sorted by (time, id), so the last match is the latest
    return best


def build_chain(
    profile: ProfileData, download: Download, config: ChainConfig, stitch_referrer: bool = False
) -> Chain:
    """Follow from_visit links from the download's page back to a root.

    Only the browser's own from_visit links are followed. When the opt-in referrer stitch is on,
    a single truncated gap may be bridged by an earlier visit to the referrer URL; the step after
    that bridge carries ``link == "inferred"``.
    """
    path: list[Step] = []  # leaf first
    seen: set[int] = set()
    chain = Chain(profile.name, profile.browser, download, [], ROOT_UNKNOWN)
    current = download.anchor_visit_id
    stitch_tried = False
    linked = False
    if current is None:
        chain.notes.append("no page visit could be tied to this download")
    elif len(download.anchor_candidates) > 1:
        others = ", ".join(str(i) for i in download.anchor_candidates if i != current)
        chain.notes.append(
            f"ambiguous start: {download.anchor_via} was visited {len(download.anchor_candidates)} "
            f"times before the download; the latest (visit {current}) was used, so the root may "
            f"differ if the download came from another visit ({others})"
        )
    while current is not None:
        visit = profile.visits.get(current)
        if visit is None and current in profile.skipped_visits:
            # Unreadable is not purged: the browser may still hold the visit, so no truncation
            # claim and no stitching over it.
            chain.root_class = ROOT_UNREADABLE
            chain.missing_visit_id = current
            chain.notes.append(
                f"from_visit {current} points to a visit that could not be read "
                f"({profile.skipped_visits[current]}); see the profile warnings"
            )
            break
        if visit is None:
            if stitch_referrer and not stitch_tried and download.referrer and path:
                stitch_tried = True
                match = _find_referrer_visit(profile, download.referrer, path[-1].visit, seen)
                if match is not None:
                    chain.notes.append(
                        f"from_visit {current} is purged; inferred visit {match.id} from the "
                        "referrer URL"
                    )
                    path[-1] = Step(path[-1].visit, "inferred")
                    linked = True
                    current = match.id
                    continue
            chain.root_class = ROOT_TRUNCATED
            chain.missing_visit_id = current
            chain.notes.append(f"from_visit {current} points to a purged visit")
            break
        if current in seen:
            ids = [s.visit.id for s in path]
            chain.root_class = ROOT_CYCLE
            chain.cycle_visit_ids = tuple(ids[ids.index(current) :])
            chain.notes.append("from_visit links form a cycle")
            break
        seen.add(current)
        path.append(Step(visit, "from_visit"))
        if visit.from_visit == 0:
            referrer = "" if linked else download.referrer
            chain.root_class = classify_root(visit, profile.browser, referrer, config)
            break
        current = visit.from_visit
    steps = path[::-1]
    if steps:
        steps[0] = Step(steps[0].visit, "start")
    chain.steps = steps
    chain.root_inferred = linked and chain.root_class not in (
        ROOT_TRUNCATED,
        ROOT_CYCLE,
        ROOT_UNREADABLE,
    )
    chain.issues = check_chain(chain)
    return chain


def check_chain(chain: Chain) -> list[str]:
    """Invariants every chain must satisfy: no repeated visit and non-decreasing time."""
    issues = []
    ids = [s.visit.id for s in chain.steps]
    if len(ids) != len(set(ids)):
        issues.append("repeated_visit")
    if chain.root_class == ROOT_CYCLE:
        return issues  # the order of a looped walk carries no meaning
    moments = [s.visit.time for s in chain.steps] + [chain.download.start]
    for i in range(1, len(moments)):
        if moments[i] < moments[i - 1]:
            where = f"visit_{chain.steps[i].visit.id}" if i < len(chain.steps) else "download"
            issues.append(f"time_regression_at_{where}")
    return issues


def build_chains(
    profiles: list[ProfileData], config: ChainConfig | None = None, stitch_referrer: bool = False
) -> list[Chain]:
    """One chain per download across all profiles, ordered by (profile, download id)."""
    config = config or ChainConfig()
    chains = [
        build_chain(profile, download, config, stitch_referrer)
        for profile in profiles
        for download in profile.downloads
    ]
    chains.sort(key=lambda c: (c.profile, c.download.id))
    return chains
