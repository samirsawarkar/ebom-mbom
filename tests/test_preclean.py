"""Deterministic EBOM pre-clean layer."""
from ebom_to_mbom.models import EBOMItem
from ebom_to_mbom.preclean import clean_ebom_input


def test_drops_empty_code_zero_qty_noise():
    rows = [
        EBOMItem("", "x", 1, "pcs", "", None),
        EBOMItem("A", "ok", 0, "pcs", "", None),
        EBOMItem("B", "dummy part", 1, "pcs", "", None),
        EBOMItem("C", "ok", 2, "pcs", "", None),
    ]
    out, rep = clean_ebom_input(rows)
    assert len(out) == 1 and out[0].item_code == "C"
    assert rep["removed_count"] == 3


def test_mm_to_m_and_dedupe_within_2pct():
    rows = [
        EBOMItem("W", "Copper wire", 20000, "mm", "", None),
        EBOMItem("W", "Copper wire", 20, "m", "", None),
    ]
    out, rep = clean_ebom_input(rows)
    assert len(out) == 1
    assert abs(out[0].qty - 20.0) < 0.01
    assert out[0].unit.lower() in ("m",)


def test_orphan_remap_to_similar_code():
    rows = [
        EBOMItem("SA-001", "Asm", 1, "pcs", "", None),
        EBOMItem("X", "Bolt", 1, "pcs", "", parent="SA-01"),
    ]
    out, rep = clean_ebom_input(rows)
    assert len(out) == 2
    child = next(x for x in out if x.item_code == "X")
    assert child.parent == "SA-001"


def test_basic_type_hint_bolt():
    rows = [EBOMItem("B", "Hex fastener M8", 1, "pcs", "", None)]
    out, rep = clean_ebom_input(rows)
    assert out[0].preclean_extra_tags == ("bolt",)


def test_fastener_without_thread_no_bolt_hint():
    rows = [EBOMItem("F", "Hex fastener generic", 1, "pcs", "", None)]
    out, rep = clean_ebom_input(rows)
    assert out[0].preclean_extra_tags is None


def test_weak_description_sets_preclean_unsafe_flag():
    rows = [EBOMItem("Z", "abcdefgh", 1, "pcs", "", None)]
    out, rep = clean_ebom_input(rows)
    assert out[0].item_code == "Z"
    assert out[0].preclean_extra_tags is None
    assert out[0].preclean_flag == "UNSAFE"


def test_multi_parent_same_item_not_auto_dropped():
    rows = [
        EBOMItem("SA-A", "Asm A", 1, "pcs", "", None),
        EBOMItem("SA-B", "Asm B", 1, "pcs", "", None),
        EBOMItem("P", "Part", 1, "pcs", "", parent="SA-A"),
        EBOMItem("P", "Part", 1, "pcs", "", parent="SA-A"),
        EBOMItem("P", "Part", 1, "pcs", "", parent="SA-B"),
    ]
    out, rep = clean_ebom_input(rows)
    # No dominant-parent auto-fix: two P under SA-A dedupe to one; one P under SA-B kept.
    assert len(out) == 4
    ps = sorted((x.parent, x.qty) for x in out if x.item_code == "P")
    assert ps == [("SA-A", 1.0), ("SA-B", 1.0)]
