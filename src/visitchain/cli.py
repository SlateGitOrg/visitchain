"""Command line interface: downloads, trace, timeline and demo."""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from . import __version__
from .chain import Chain, ChainConfig, build_chains, load_config
from .collection import load_collection
from .model import HistoryError, ProfileData
from .report import (
    chain_dict,
    event_dict,
    render_downloads,
    render_timeline,
    render_trace,
    to_json,
    warning_dicts,
    with_warnings,
)
from .synth import INVOICE_FILE, TRUNCATED_FILE, generate
from .time import parse_utc
from .timeline import build_timeline


def _add_chain_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--stitch-referrer",
        action="store_true",
        help="bridge a truncated chain by referrer URL; the hop is labelled inferred",
    )
    parser.add_argument(
        "--search-patterns",
        type=Path,
        metavar="FILE",
        help="JSON list of regular expressions that identify search-results URLs",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="visitchain",
        description="Trace browser downloads to their root cause through visit chains.",
    )
    parser.add_argument("--version", action="version", version=f"visitchain {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("downloads", help="list every download with its root classification")
    p.add_argument("collection", type=Path, help="directory of profiles, or one database file")
    _add_chain_options(p)

    p = sub.add_parser("trace", help="show the full chain behind one download")
    p.add_argument("collection", type=Path)
    p.add_argument("download", help="profile:id, a bare id, or a file name")
    _add_chain_options(p)

    p = sub.add_parser("timeline", help="merge all profiles into one UTC timeline")
    p.add_argument("collection", type=Path)
    p.add_argument("--around", required=True, help="ISO 8601 timestamp, e.g. 2026-03-12T09:41:00Z")
    p.add_argument("--minutes", type=int, default=10, help="half-width of the window in minutes")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("demo", help="generate the seeded sample collection and trace it")
    p.add_argument("--out", type=Path, help="keep the generated collection in this directory")
    return parser


def _chains(args) -> tuple[list[ProfileData], list[Chain]]:
    config = load_config(args.search_patterns) if args.search_patterns else ChainConfig()
    profiles = load_collection(args.collection)
    return profiles, build_chains(profiles, config, args.stitch_referrer)


def _select(chains: list[Chain], selector: str) -> Chain:
    matches = [c for c in chains if selector in (c.key, str(c.download.id), c.download.filename)]
    if not matches:
        raise HistoryError(f"no download matches {selector!r}")
    if len(matches) > 1:
        keys = ", ".join(c.key for c in matches)
        raise HistoryError(f"{selector!r} is ambiguous; use one of: {keys}")
    return matches[0]


def _cmd_downloads(args) -> str:
    profiles, chains = _chains(args)
    if args.json:
        return to_json(
            {"downloads": [chain_dict(c) for c in chains], "warnings": warning_dicts(profiles)}
        )
    return with_warnings(render_downloads(chains), profiles)


def _cmd_trace(args) -> str:
    profiles, chains = _chains(args)
    chain = _select(chains, args.download)
    own = [p for p in profiles if p.name == chain.profile]
    if args.json:
        return to_json({**chain_dict(chain), "warnings": warning_dicts(own)})
    return with_warnings(render_trace(chain), own)


def _cmd_timeline(args) -> str:
    profiles = load_collection(args.collection)
    events = build_timeline(profiles, parse_utc(args.around), args.minutes)
    if args.json:
        return to_json(
            {"events": [event_dict(e) for e in events], "warnings": warning_dicts(profiles)}
        )
    return with_warnings(render_timeline(events), profiles)


def _demo_in(out: Path) -> str:
    truth = generate(out)
    profiles = load_collection(out)
    parts = [
        f"Generated {sum(p['visits'] for p in truth['profiles'].values())} visits in "
        f"{len(truth['profiles'])} profiles (seed {truth['seed']}).",
        "",
        render_downloads(build_chains(profiles)),
        "",
        render_trace(_select(build_chains(profiles), INVOICE_FILE)),
        "",
        f"With --stitch-referrer, {TRUNCATED_FILE}:",
        render_trace(_select(build_chains(profiles, stitch_referrer=True), TRUNCATED_FILE)),
    ]
    return "\n".join(parts)


def _cmd_demo(args) -> str:
    if args.out:
        return _demo_in(args.out)
    with tempfile.TemporaryDirectory(prefix="visitchain-demo-") as tmp:
        return _demo_in(Path(tmp))


COMMANDS = {
    "downloads": _cmd_downloads,
    "trace": _cmd_trace,
    "timeline": _cmd_timeline,
    "demo": _cmd_demo,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        output = COMMANDS[args.command](args)
    except HistoryError as exc:
        print(f"visitchain: {exc}", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
