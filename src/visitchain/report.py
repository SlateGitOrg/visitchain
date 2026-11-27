"""Text and JSON rendering of chains and timelines."""

from __future__ import annotations

import json

from .chain import Chain, Step
from .model import ProfileData
from .time import format_utc
from .timeline import Event


def _transition_label(step: Step) -> str:
    t = step.visit.transition
    flags = sorted(q for q in t.qualifiers if q != t.kind)
    label = f"{t.kind}" + (f" [{t.core}]" if t.core != t.kind else "")
    return label + (f" ({', '.join(flags)})" if flags else "")


def step_dict(step: Step) -> dict:
    t = step.visit.transition
    return {
        "visit_id": step.visit.id,
        "time": format_utc(step.visit.time),
        "url": step.visit.url,
        "title": step.visit.title,
        "link": step.link,
        "transition": {
            "raw": t.raw,
            "core": t.core,
            "kind": t.kind,
            "qualifiers": sorted(t.qualifiers),
        },
    }


def chain_dict(chain: Chain) -> dict:
    d = chain.download
    return {
        "id": chain.key,
        "profile": chain.profile,
        "browser": chain.browser,
        "download": {
            "id": d.id,
            "filename": d.filename,
            "url": d.url,
            "url_chain": list(d.url_chain),
            "time": format_utc(d.start),
            "total_bytes": d.total_bytes,
            "state": d.state,
            "tab_url": d.tab_url,
            "referrer": d.referrer,
            "linked_by": d.anchor_via,
            "anchor_candidates": list(d.anchor_candidates),
        },
        "root_class": chain.root_class,
        "root_inferred": chain.root_inferred,
        "missing_visit_id": chain.missing_visit_id,
        "cycle_visit_ids": list(chain.cycle_visit_ids),
        "server_redirects": chain.server_redirects,
        "client_redirects": chain.client_redirects,
        "steps": [step_dict(s) for s in chain.steps],
        "notes": chain.notes,
        "issues": chain.issues,
    }


def warning_dicts(profiles: list[ProfileData]) -> list[dict]:
    return [{"profile": p.name, "message": m} for p in profiles for m in p.warnings]


def render_warnings(profiles: list[ProfileData]) -> str:
    """Footer listing every record a reader skipped; empty when nothing was skipped."""
    items = warning_dicts(profiles)
    if not items:
        return ""
    lines = [
        f"Warnings ({len(items)}): records skipped while reading, so results may be incomplete"
    ]
    lines += [f"  {w['profile']}: {w['message']}" for w in items]
    return "\n".join(lines)


def with_warnings(text: str, profiles: list[ProfileData]) -> str:
    footer = render_warnings(profiles)
    return f"{text}\n\n{footer}" if footer else text


def to_json(payload) -> str:
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False)


def _root_text(chain: Chain) -> str:
    return chain.root_class + (" (inferred)" if chain.root_inferred else "")


def render_downloads(chains: list[Chain]) -> str:
    if not chains:
        return "No downloads found."
    rows = [("ID", "TIME (UTC)", "ROOT", "VISITS", "FILE")]
    for c in chains:
        rows.append(
            (
                c.key,
                format_utc(c.download.start),
                _root_text(c),
                str(len(c.steps)),
                c.download.filename,
            )
        )
    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    return "\n".join(
        "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(r[:4])) + "  " + r[4] for r in rows
    )


def render_trace(chain: Chain) -> str:
    d = chain.download
    lines = [
        f"Download {chain.key}  {d.filename}",
        f"  profile:    {chain.profile} ({chain.browser})",
        f"  downloaded: {format_utc(d.start)}"
        + (f", {d.total_bytes} bytes" if d.total_bytes is not None else ""),
        f"  source URL: {d.url}",
        f"  root:       {_root_text(chain)}",
        f"  redirects:  {chain.server_redirects} server, {chain.client_redirects} client",
        "  chain:",
    ]
    for index, step in enumerate(chain.steps, start=1):
        marker = "  <- inferred from the referrer URL" if step.link == "inferred" else ""
        lines.append(
            f"    {index}. {format_utc(step.visit.time)}  visit {step.visit.id}  "
            f"{_transition_label(step)}{marker}"
        )
        lines.append(f"       {step.visit.url}")
    lines.append(
        f"    >> {format_utc(d.start)}  download {d.id}  {d.filename}"
        f"  (page found by {d.anchor_via}"
        + (
            f"; ambiguous, {len(d.anchor_candidates)} candidate visits"
            if len(d.anchor_candidates) > 1
            else ""
        )
        + ")"
    )
    for note in chain.notes:
        lines.append(f"  note: {note}")
    for issue in chain.issues:
        lines.append(f"  issue: {issue}")
    if chain.cycle_visit_ids:
        lines.append("  cycle visits: " + " -> ".join(map(str, chain.cycle_visit_ids)))
    return "\n".join(lines)


def event_dict(event: Event) -> dict:
    return {
        "time": format_utc(event.time),
        "profile": event.profile,
        "browser": event.browser,
        "kind": event.kind,
        "id": event.id,
        "url": event.url,
        "detail": event.detail,
    }


def render_timeline(events: list[Event]) -> str:
    if not events:
        return "No events in the window."
    return "\n".join(
        f"{format_utc(e.time)}  {e.profile}  {e.kind} {e.id}  {e.detail}  {e.url}" for e in events
    )
