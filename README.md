# visitchain

[![CI](https://github.com/SlateGitOrg/visitchain/actions/workflows/ci.yml/badge.svg)](https://github.com/SlateGitOrg/visitchain/actions/workflows/ci.yml)

![visitchain](assets/hero.png)

visitchain traces each browser download to its root cause. It reads Chromium `History` and Firefox `places.sqlite` databases from a triage collection, follows the browsers' own `from_visit` links and redirect flags back from every download, and reports where the chain starts: a typed URL, a bookmark, a search results page, or an external application such as a mail client. When history expiry has cut a chain, the root is reported as `truncated` rather than guessed. It uses only the Python standard library at runtime, and opens every database through a private copy.

## The problem

When an employee's laptop runs a malicious installer, the root-cause question is how it arrived: which email link, sponsored search result or typo-squatted domain led, through which redirects, to the download. History viewers show a flat list of URLs with Chromium's 1601-epoch microsecond timestamps and bit-packed transition codes, so analysts blame the last page visited and miss the redirect chain, or the external application that opened the first link. The evidence is in the databases, but it is spread across `visits.from_visit`, transition qualifier bits and the download tables.

## How it works

```mermaid
flowchart TD
    A[Profile collection<br/>Chromium History, Firefox places.sqlite] --> B[Chromium and Firefox readers<br/>read-only copy of each database]
    B --> C[One visit model<br/>decoded transitions, UTC times]
    C --> D[Index visits by id<br/>from_visit parent links]
    D --> E[Each download walked back to a root]
    E --> F{Root found?}
    F -->|from_visit = 0| G[Classify: typed, bookmark,<br/>search, external application]
    F -->|from_visit points to a purged visit| H[Mark truncated]
    F -->|visit repeats| I[Report cycle]
    H -.->|opt-in --stitch-referrer| J[Bridge by referrer URL<br/>labelled inferred]
    G --> K[Report: text or JSON]
    H --> K
    I --> K
    J --> K
```

1. `visitchain.chromium` and `visitchain.firefox` copy each database (and its `-wal` file) into a temporary directory and query the copy with `PRAGMA query_only`. The evidence file is never opened by SQLite.
2. `visitchain.time` converts WebKit time (microseconds since 1601-01-01) and PRTime (microseconds since 1970-01-01) to UTC. `visitchain.transitions` decodes Chromium's core type and qualifier bits (`CHAIN_START` 0x10000000, `CHAIN_END` 0x20000000, `CLIENT_REDIRECT` 0x40000000, `SERVER_REDIRECT` 0x80000000, `FORWARD_BACK`, `FROM_ADDRESS_BAR`) and Firefox visit types into one model: `link`, `typed`, `bookmark`, `server_redirect`, `client_redirect`, `download`, `back_forward` (anything else is `other`).
3. `visitchain.chain` starts from the page that launched each download. In Chromium that is the latest visit of `downloads.tab_url` at or before the download start (falling back to the URL chain); in Firefox it is the `from_visit` of the type-7 download visit, whose destination comes from the `downloads/destinationFileURI` annotation. It then follows `from_visit` until it reaches 0.
4. The first visit is classified: a URL matching a search-results pattern is `search`; a typed visit is `typed`; a bookmark visit is `bookmark`; a link that starts a chain with no referrer is `external application`. A `from_visit` that points to a missing visit gives `truncated`. A repeated visit id gives `cycle`, reported and never looped.
5. `visitchain.timeline` merges visits and Chromium downloads from every profile into one UTC listing sorted by (time, profile, kind, id).

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Generate the seeded sample collection, list its downloads and trace two of them
.venv/bin/visitchain demo --out .tmp/demo

# The same steps on a collection directory (one sub-directory per profile)
.venv/bin/visitchain downloads .tmp/demo
.venv/bin/visitchain trace .tmp/demo invoice_0423.zip
.venv/bin/visitchain trace .tmp/demo cadtool_setup.exe --stitch-referrer
.venv/bin/visitchain timeline .tmp/demo --around 2026-03-12T09:41:10Z --minutes 5
.venv/bin/visitchain downloads .tmp/demo --json
```

`trace` accepts `profile:id`, a bare id (an error if two profiles share it) or the file name. A collection is any directory that contains `History` or `places.sqlite` files at most five levels down; the profile name is the relative directory. Extra search engines can be added with `--search-patterns patterns.json`, a JSON list of regular expressions.

## Example output

The data is synthetic: `visitchain.synth` (seed 137) writes one Chromium and one Firefox profile with seven days and about 3,000 visits each, plus five planted scenarios. This is `visitchain demo`, with the second trace elided:

```text
Generated 6000 visits in 2 profiles (seed 137).

ID                    TIME (UTC)                   ROOT                  VISITS  FILE
chromium-default:1    2026-03-09T10:06:40.000000Z  truncated             2       cadtool_setup.exe
chromium-default:2    2026-03-10T14:12:41.000000Z  typed                 1       install-guide.pdf
chromium-default:3    2026-03-11T11:05:00.000000Z  typed                 2       hashcheck.zip
chromium-default:4    2026-03-12T09:41:18.000000Z  external application  4       invoice_0423.zip
firefox-default:2074  2026-03-11T15:30:12.000000Z  search                4       setup.msi

Download chromium-default:4  invoice_0423.zip
  profile:    chromium-default (chromium)
  downloaded: 2026-03-12T09:41:18.000000Z, 482113 bytes
  source URL: https://secure-invoice-view.example/dl/invoice_0423.zip
  root:       external application
  redirects:  2 server, 1 client
  chain:
    1. 2026-03-12T09:41:02.000000Z  visit 2321  link (chain_start)
       https://lnk.example/3fQ9a
    2. 2026-03-12T09:41:02.300000Z  visit 2322  server_redirect [link]
       https://track.mailmetrics.example/c?u=3fQ9a
    3. 2026-03-12T09:41:02.600000Z  visit 2323  server_redirect [link]
       https://invoice-portal.example/redir?id=0423
    4. 2026-03-12T09:41:04.100000Z  visit 2324  client_redirect [link] (chain_end)
       https://secure-invoice-view.example/doc/0423
    >> 2026-03-12T09:41:18.000000Z  download 4  invoice_0423.zip  (page found by tab_url)

With --stitch-referrer, cadtool_setup.exe:
...
```

The truncated chain, with `--stitch-referrer`, gains one hop that is labelled as inferred:

```text
Download chromium-default:1  cadtool_setup.exe
  profile:    chromium-default (chromium)
  downloaded: 2026-03-09T10:06:40.000000Z, 9120400 bytes
  source URL: https://cadtools-mirror.example/files/cadtool_setup.exe
  root:       bookmark (inferred)
  redirects:  0 server, 0 client
  chain:
    1. 2026-03-08T17:20:00.000000Z  visit 770  bookmark [auto_bookmark] (chain_end, chain_start)
       https://forum.example.net/threads/free-cad-tools
    2. 2026-03-09T10:06:11.000000Z  visit 991  link (chain_end, chain_start)  <- inferred from the referrer URL
       https://cadtools-mirror.example/get/cadtool
    3. 2026-03-09T10:06:20.000000Z  visit 992  link (chain_end, chain_start)
       https://cadtools-mirror.example/get/cadtool/download
    >> 2026-03-09T10:06:40.000000Z  download 1  cadtool_setup.exe  (page found by tab_url)
  note: from_visit 989 is purged; inferred visit 770 from the referrer URL
```

## Design decisions

- **Only the browsers' own links build a chain.** `from_visit` and the redirect qualifiers are evidence; a missing parent is reported as `truncated`. The cost is that a chain broken by expiry stays short even when an analyst could guess the missing page.
- **Referrer stitching is opt-in and labelled.** With `--stitch-referrer`, one truncated gap may be bridged to the latest earlier visit of the download's referrer URL (`tab_referrer_url`, so Chromium only). The step after the bridge carries `link: inferred`, the note says so, and the root class is shown as `(inferred)`. The visit it finds may be a different visit to the same URL than the one the user actually came from.
- **A skipped record is a warning, never silent.** A visit with an unreadable time or no `urls` row, and a download with an unreadable time, are skipped and listed under `Warnings` in the text output and in a `warnings` list in the JSON of `downloads`, `trace` and `timeline`. A chain that reaches a skipped visit has root `unreadable`, not `truncated`: the visit was not purged, so the report makes no expiry claim and `--stitch-referrer` does not bridge it.
- **A tab URL visited more than once is flagged.** The Chromium start page is the latest top-level visit of `tab_url` at or before the download, which can be the wrong visit if the URL was opened several times. When there is more than one candidate, the trace says `ambiguous`, names the other visits in a note, and the JSON lists them in `download.anchor_candidates`; the root may differ if the download came from an earlier visit.
- **Copy, then open.** Each database is copied to a temporary directory with its `-wal` file and queried with `query_only`, so a live or collected profile is never modified. The price is a copy per run; tests check that SHA-256 of every source file is unchanged.
- **One model, with the raw value kept.** Chromium and Firefox are mapped to eight kinds, but each decoded transition also keeps the raw integer, the browser's core name and the qualifier set, so `server_redirect [link]` can be checked against the original code.
- **Redirects are counted from visits.** A server redirect is a visit whose transition carries the server-redirect bit (Chromium) or has type 5 or 6 (Firefox); the report counts those visits in the chain. Firefox records no client redirects, so that count is always 0 for it.
- **Chains are walked backwards only.** Each download is followed from its page to the root through parent links; the tool does not build a children index, so sibling or fan-out branches (other pages opened from the same parent) are not reported.
- **Firefox roots carry weaker evidence.** Firefox keeps no chain-start flag and no referrer for downloads, so every Firefox visit with `from_visit` 0 that is a plain link is reported as `external application`, by construction rather than from a recorded signal. Treat it as "not reached from another visit in this history".
- **An address-bar search can read as typed.** Chromium's `generated` transition (omnibox search) maps to `typed`; a search on an engine outside the pattern list (see `--search-patterns`) is rooted as `typed`, not `search`.
- **Firefox download details are per place.** Download annotations are keyed by the place, so downloading the same URL twice yields two downloads that share one destination and one metadata record.
- **Back and forward keep their parent.** A back/forward visit is followed through its `from_visit` like any other and shown as `back_forward`, so the earlier navigation that produced the page stays in the chain.

## Testing

```bash
GITHUB_ACTIONS=true CI=true COLUMNS=80 .venv/bin/python -m pytest -q
```

106 tests pass. They cover:

- timestamp and transition decoding against hand-computed values (WebKit `13417954205250000` and PRTime `1773480605250000` both give `2026-03-14T09:30:05.250000Z`; `805306368` and `2147483649` decode as documented), with Hypothesis round-trips;
- readers and chains on hand-built fixture databases under `tests/fixtures/collection` (about 50 KB, including one deliberate `from_visit` cycle, one purged parent and one stitchable referrer), with expected chains worked out on paper;
- the five planted scenarios recovered from the seeded profiles and compared with `ground_truth.json`;
- invariants over every chain in both profiles: no repeated visit id, non-decreasing times;
- the CLI: text and JSON output, ambiguous and unknown selectors, timeline ordering and stability, and an unchanged SHA-256 of the source databases after every command, and a timeline that is identical under different `PYTHONHASHSEED` values;
- the committed fixture databases, rebuilt by `tests/fixtures/build_fixtures.py` and compared table by table.

Lint and format (ruff 0.17.6, pinned in the dev extra): `.venv/bin/ruff check .` and `.venv/bin/ruff format --check .`.

## Project layout

```text
src/visitchain/
  time.py         WebKit and PRTime to UTC
  transitions.py  Chromium qualifier bits, Firefox visit types, unified kinds
  model.py        Visit, Download, ProfileData
  sqlite_util.py  read-only copies of evidence databases
  chromium.py     History reader, download to page-visit resolution
  firefox.py      places.sqlite reader, download annotations
  collection.py   profile discovery in a triage collection
  chain.py        from_visit walk, root classes, referrer stitching
  timeline.py     merged UTC timeline
  report.py       text and JSON rendering
  synth.py        seeded profile generator with planted scenarios
  cli.py          downloads, trace, timeline, demo
tests/            unit, reader, chain, synthetic-data and CLI tests
tests/fixtures/   hand-built databases and the script that rebuilds them
```

## License

MIT
