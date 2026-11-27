import pytest
from hypothesis import given
from hypothesis import strategies as st

from visitchain import transitions as tr


def test_chromium_link_with_chain_start_and_end():
    t = tr.decode_chromium(805306368)
    assert t.core == "link"
    assert t.qualifiers == {"chain_start", "chain_end"}
    assert t.kind == tr.LINK


def test_chromium_typed_server_redirect():
    t = tr.decode_chromium(2147483649)
    assert t.core == "typed"
    assert t.qualifiers == {"server_redirect"}
    assert t.kind == tr.SERVER_REDIRECT


@pytest.mark.parametrize(
    ("raw", "kind"),
    [
        (0x00000000, tr.LINK),
        (0x00000001, tr.TYPED),
        (0x00000002, tr.BOOKMARK),
        (0x00000005, tr.TYPED),
        (0x40000000, tr.CLIENT_REDIRECT),
        (0x01000000, tr.BACK_FORWARD),
        (0x01000001, tr.BACK_FORWARD),
        (0x00000008, tr.OTHER),
        (0x00000003, tr.OTHER),
        (0x80000000 | 0x40000000, tr.SERVER_REDIRECT),
    ],
)
def test_chromium_kind_mapping(raw, kind):
    assert tr.decode_chromium(raw).kind == kind


def test_chromium_qualifier_bits_have_documented_values():
    expected = {
        "chain_start": 0x10000000,
        "chain_end": 0x20000000,
        "client_redirect": 0x40000000,
        "server_redirect": 0x80000000,
        "forward_back": 0x01000000,
        "from_address_bar": 0x02000000,
    }
    for name, bit in expected.items():
        assert name in tr.decode_chromium(bit).qualifiers


def test_unknown_chromium_core_is_kept_not_guessed():
    t = tr.decode_chromium(0x2A)
    assert t.core == "core_42"
    assert t.kind == tr.OTHER


@pytest.mark.parametrize(
    ("raw", "core", "kind"),
    [
        (1, "link", tr.LINK),
        (2, "typed", tr.TYPED),
        (3, "bookmark", tr.BOOKMARK),
        (5, "redirect_permanent", tr.SERVER_REDIRECT),
        (6, "redirect_temporary", tr.SERVER_REDIRECT),
        (7, "download", tr.DOWNLOAD),
        (9, "reload", tr.OTHER),
    ],
)
def test_firefox_visit_types(raw, core, kind):
    t = tr.decode_firefox(raw)
    assert (t.core, t.kind) == (core, kind)
    assert t.qualifiers == frozenset()


@given(st.integers(min_value=0, max_value=0xFFFFFFFF))
def test_chromium_decoding_matches_the_bit_layout(raw):
    t = tr.decode_chromium(raw)
    assert t.raw == raw
    assert t.qualifiers == {name for bit, name in tr.CHROMIUM_QUALIFIERS if raw & bit}
    assert t.core == tr.CHROMIUM_CORE.get(raw & tr.CORE_MASK, f"core_{raw & tr.CORE_MASK}")
