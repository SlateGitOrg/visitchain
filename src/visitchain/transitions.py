"""Decode Chromium transition codes and Firefox visit types into one model."""

from __future__ import annotations

from dataclasses import dataclass

# Unified kinds.
LINK = "link"
TYPED = "typed"
BOOKMARK = "bookmark"
SERVER_REDIRECT = "server_redirect"
CLIENT_REDIRECT = "client_redirect"
DOWNLOAD = "download"
BACK_FORWARD = "back_forward"
OTHER = "other"

# Chromium qualifier bits (ui::PageTransition).
BLOCKED = 0x00800000
FORWARD_BACK = 0x01000000
FROM_ADDRESS_BAR = 0x02000000
HOME_PAGE = 0x04000000
FROM_API = 0x08000000
CHAIN_START = 0x10000000
CHAIN_END = 0x20000000
CLIENT_REDIRECT_BIT = 0x40000000
SERVER_REDIRECT_BIT = 0x80000000

CORE_MASK = 0xFF
QUALIFIER_MASK = 0xFFFFFF00

CHROMIUM_CORE = {
    0: "link",
    1: "typed",
    2: "auto_bookmark",
    3: "auto_subframe",
    4: "manual_subframe",
    5: "generated",
    6: "auto_toplevel",
    7: "form_submit",
    8: "reload",
    9: "keyword",
    10: "keyword_generated",
}

CHROMIUM_QUALIFIERS = (
    (BLOCKED, "blocked"),
    (FORWARD_BACK, "forward_back"),
    (FROM_ADDRESS_BAR, "from_address_bar"),
    (HOME_PAGE, "home_page"),
    (FROM_API, "from_api"),
    (CHAIN_START, "chain_start"),
    (CHAIN_END, "chain_end"),
    (CLIENT_REDIRECT_BIT, "client_redirect"),
    (SERVER_REDIRECT_BIT, "server_redirect"),
)

# Firefox nsINavHistoryService visit types.
FIREFOX_TYPES = {
    1: ("link", LINK),
    2: ("typed", TYPED),
    3: ("bookmark", BOOKMARK),
    4: ("embed", OTHER),
    5: ("redirect_permanent", SERVER_REDIRECT),
    6: ("redirect_temporary", SERVER_REDIRECT),
    7: ("download", DOWNLOAD),
    8: ("framed_link", OTHER),
    9: ("reload", OTHER),
}

_CHROMIUM_KIND_BY_CORE = {
    "link": LINK,
    "form_submit": LINK,
    "auto_toplevel": LINK,
    "typed": TYPED,
    "generated": TYPED,
    "keyword": TYPED,
    "keyword_generated": TYPED,
    "auto_bookmark": BOOKMARK,
}


@dataclass(frozen=True)
class Transition:
    """A decoded transition: raw value, browser-specific core name, qualifiers, unified kind."""

    raw: int
    core: str
    qualifiers: frozenset[str]
    kind: str


def decode_chromium(raw: int) -> Transition:
    value = raw & 0xFFFFFFFF
    core = CHROMIUM_CORE.get(value & CORE_MASK, f"core_{value & CORE_MASK}")
    qualifiers = frozenset(name for bit, name in CHROMIUM_QUALIFIERS if value & bit)
    if "server_redirect" in qualifiers:
        kind = SERVER_REDIRECT
    elif "client_redirect" in qualifiers:
        kind = CLIENT_REDIRECT
    elif "forward_back" in qualifiers:
        kind = BACK_FORWARD
    else:
        kind = _CHROMIUM_KIND_BY_CORE.get(core, OTHER)
    return Transition(raw=value, core=core, qualifiers=qualifiers, kind=kind)


def decode_firefox(raw: int) -> Transition:
    core, kind = FIREFOX_TYPES.get(raw, (f"type_{raw}", OTHER))
    return Transition(raw=raw, core=core, qualifiers=frozenset(), kind=kind)
