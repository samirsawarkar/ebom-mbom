"""tests/test_normalization.py — Phase 6 entity resolution and normalization."""
from pathlib import Path

import pytest

from ebom_to_mbom import Convertor
from ebom_to_mbom.models import EBOMItem
from ebom_to_mbom.normalization import description_similarity, normalize_items

TC2_PATH = Path(__file__).parent.parent / "test_case_2.csv"


def test_rm001_same_qty_deduplicated():
    items = [
        EBOMItem("RM-001", "Mild Steel Sheet 1.5mm", 45, "kg", "mechanical", None),
        EBOMItem("RM-001", "MS Sheet (1.5 mm)", 45, "kg", "", None),
    ]
    out, rep = normalize_items(items)
    assert len(out) == 1
    assert out[0].qty == pytest.approx(45.0)
    assert out[0].merge_type == "deduplicated"
    assert rep["merged_items"][0]["merge_type"] == "deduplicated"


def test_rm003_inconsistent_length_qty_is_conflict_not_sum():
    """Same code + compatible spec + high text similarity, but qty band >20% after canonical units → no silent merge."""
    items = [
        EBOMItem("RM-003", "Copper Wire 2.5mm", 20, "m", "", None),
        EBOMItem("RM-003", "Copper Wiring (2.5 mm)", 2000, "mm", "", None),
    ]
    out, rep = normalize_items(items)
    assert len(out) == 2
    assert not rep["merged_items"]
    assert len(rep["conflicts"]) == 1
    assert rep["conflicts"][0]["reason"] == "qty_spread_exceeds_tolerance"


def test_pc006_keyword_merge_deduplicate_same_qty():
    """Same amp and pole fingerprint required for breakers (1P ≠ 3P)."""
    items = [
        EBOMItem("PC-006", "MCB 1P 20A", 12, "units", "power", None),
        EBOMItem("PC-006", "Miniature circuit breaker 1P 20A", 12, "unit", "", None),
    ]
    out, rep = normalize_items(items)
    assert len(out) == 1
    assert out[0].qty == pytest.approx(12.0)
    assert out[0].merge_type == "deduplicated"
    assert rep["merged_items"][0]["merge_type"] == "deduplicated"
    assert out[0].unit == "pcs"
    assert description_similarity(items[0].description, items[1].description) >= 0.85


def test_breaker_1p_vs_3p_same_amp_no_merge():
    items = [
        EBOMItem("B-001", "MCB 1P 20A", 1, "pcs", "", None),
        EBOMItem("B-001", "MCB 3P 20A", 1, "pcs", "", None),
    ]
    out, rep = normalize_items(items)
    assert len(out) == 2
    assert not rep["merged_items"]
    assert any(c.get("reason") == "spec_mismatch" for c in rep["conflicts"])


def test_rm030_no_merge_conflict():
    items = [
        EBOMItem("RM-030", "Industrial Grease", 1, "ml", "", None),
        EBOMItem("RM-030", "Lubrication Oil", 0.001, "L", "", None),
    ]
    out, rep = normalize_items(items)
    assert len(out) == 2
    assert len(rep["merged_items"]) == 0
    assert len(rep["conflicts"]) == 1
    c = rep["conflicts"][0]
    assert c["item_code"] == "RM-030"
    assert c["issue"] == "possible_duplicate"
    assert c["reason"] in (
        "similarity_below_threshold",
        "incompatible_units",
        "spec_mismatch",
    )
    assert len(c["candidates"]) == 2
    assert c.get("severity") in ("HIGH", "MEDIUM")
    assert "reason_label" in c


def test_parent_mismatch_conflict_two_rows():
    items = [
        EBOMItem("X-001", "Identical description line", 1, "pcs", "", "SA-001"),
        EBOMItem("X-001", "Identical description line", 1, "pcs", "", "SA-002"),
    ]
    out, rep = normalize_items(items)
    assert len(out) == 2
    assert any(c.get("reason") == "parent_mismatch" for c in rep["conflicts"])


def test_convert_test_case_2_normalization_report():
    if not TC2_PATH.exists():
        pytest.skip("test_case_2.csv missing")
    result = Convertor().convert(TC2_PATH)
    nr = result.normalization_report
    assert nr.get("stage") == "strict_normalize"
    assert nr.get("input_rows") == nr.get("output_rows")
    assert "rows_changed" in nr
    assert "unknown_units_seen" in nr
