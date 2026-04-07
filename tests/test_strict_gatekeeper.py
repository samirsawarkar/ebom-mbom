"""Strict gatekeeper validation tests: rule, dataset, and mutation layers."""
from ebom_to_mbom.models import EBOMItem
from ebom_to_mbom.strict_gatekeeper import normalize_items_strict, validate_ebom_strict


def _valid_dataset() -> list[EBOMItem]:
    return [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("RM-001", "Steel Sheet", 10, "kg", "mechanical", "SA-100"),
    ]


# Layer A — Rule tests
def test_rule_invalid_quantity_blocks():
    rows = _valid_dataset()
    rows[2].qty = 0
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "BLOCKED"
    assert any(x["issue_type"] == "invalid_quantity" for x in rep["blocking_issues"])
    assert rep["summary"]["blocking_count"] >= 1


def test_rule_unknown_unit_blocks():
    rows = _valid_dataset()
    rows[2].unit = "box"
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "BLOCKED"
    assert any(x["issue_type"] == "unknown_unit" for x in rep["blocking_issues"])


def test_rule_direct_root_leaf_is_review_not_block():
    """Buy parts / consumables on top-level product are normal in EBOM exports."""
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("RM-001", "Steel Sheet", 10, "kg", "mechanical", "SA-100"),
        EBOMItem("RM-002", "Paint", 1, "L", "consumable", "PRD-001"),
        EBOMItem("CM-001", "Fan", 1, "pcs", "cooling", "PRD-001"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    assert rep["block_erp"] is False
    assert not any(x["issue_type"] == "invalid_hierarchy_attachment" for x in rep["blocking_issues"])
    rev_types = {x["issue_type"] for x in rep["review_issues"]}
    assert "invalid_hierarchy_attachment" in rev_types


def test_rule_cross_parent_conflict_is_review_only():
    # Two sub-assemblies under root so RM-001 is never a direct child of root.
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("SA-200", "Mechanical Assembly", 1, "pcs", "mechanical", "PRD-001"),
        EBOMItem("RM-001", "Steel Sheet", 10, "kg", "mechanical", "SA-100"),
        EBOMItem("RM-001", "Steel Sheet", 5, "kg", "mechanical", "SA-200"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    assert rep["blocking_issues"] == []
    assert any(x["issue_type"] == "cross_parent_conflict" for x in rep["review_issues"])
    assert rep["summary"]["review_count"] >= 1
    assert rep["summary"]["blocking_count"] == 0


def test_rule_identity_low_overlap_blocks():
    """Different specs + low text overlap → identity BLOCK (not same-signature REVIEW)."""
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("DUP-01", "hex bolt M8 grade A", 1, "pcs", "mechanical", "SA-100"),
        EBOMItem("DUP-01", "hydraulic oil ISO VG 32 drum", 1, "pcs", "mechanical", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "BLOCKED"
    assert any(x["issue_type"] == "identity_conflict" for x in rep["blocking_issues"])


def test_rule_identity_high_overlap_review():
    shared = "alfa bravo charlie delta echo foxtrot golf "
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("DUP-02", shared + "wire 25A", 2, "pcs", "power", "SA-100"),
        EBOMItem("DUP-02", shared + "wire 40A", 2, "pcs", "power", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    assert any(x["issue_type"] == "identity_conflict" for x in rep["review_issues"])
    assert any(x["issue_type"] == "spec_conflict" for x in rep["review_issues"])


def test_rule_spec_conflict_qty_mismatch_blocks():
    """Low description overlap: spec REVIEW path from Jaccard does not apply → BLOCK on qty mismatch."""
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("DUP-03", "channel mount 25A fuse", 2, "pcs", "power", "SA-100"),
        EBOMItem("DUP-03", "ductile housing 40A breaker", 3, "pcs", "power", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "BLOCKED"
    assert any(x["issue_type"] == "spec_conflict" for x in rep["blocking_issues"])


def test_mixed_block_and_review_lists():
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("SA-200", "Mechanical Assembly", 1, "pcs", "mechanical", "PRD-001"),
        EBOMItem("RM-001", "Steel Sheet", 10, "kg", "mechanical", "SA-100"),
        EBOMItem("RM-001", "Steel Sheet", 5, "kg", "mechanical", "SA-200"),
        EBOMItem("BAD", "x", 0, "pcs", "mechanical", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "BLOCKED"
    assert any(x["issue_type"] == "invalid_quantity" for x in rep["blocking_issues"])
    assert any(x["issue_type"] == "cross_parent_conflict" for x in rep["review_issues"])


# Layer B — Dataset tests
def test_dataset_valid_passes():
    norm, _ = normalize_items_strict(_valid_dataset())
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    assert rep["blocking_issues"] == []
    assert rep["review_issues"] == []
    assert rep["summary"]["blocking_count"] == 0
    assert rep["summary"]["review_count"] == 0


def test_dataset_invalid_root_blocks():
    rows = _valid_dataset() + [EBOMItem("PRD-XYZ", "Alt Root", 1, "pcs", "mechanical", None)]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "BLOCKED"
    assert any(x["issue_type"] == "invalid_root_structure" for x in rep["blocking_issues"])


# Layer C — Mutation tests
def test_mutation_single_parent_break_blocks():
    """Non-industrial parent token (no XX-### pattern) → invalid_parent BLOCK."""
    rows = _valid_dataset()
    rows[2].parent = "XYZZY"
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "BLOCKED"
    assert any(x["issue_type"] == "invalid_parent" for x in rep["blocking_issues"])


def test_invalid_parent_industrial_pattern_is_review_not_block():
    """Missing parent with SA-xxx pattern → REVIEW; SA-100 must have a child so it is not a leaf under root."""
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("OK-001", "OK child", 1, "pcs", "mechanical", "SA-100"),
        EBOMItem("RM-001", "Steel Sheet", 10, "kg", "mechanical", "SA-404"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    assert not any(x["issue_type"] == "invalid_parent" for x in rep["blocking_issues"])
    assert any(x["issue_type"] == "invalid_parent" for x in rep["review_issues"])


def test_mutation_benign_industrial_reuse_cross_parent_passes_with_review():
    """Duplicate part under two parents: review-only, pipeline may proceed."""
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("SA-200", "Mechanical Assembly", 1, "pcs", "mechanical", "PRD-001"),
        EBOMItem("RM-001", "Steel Sheet", 10, "kg", "mechanical", "SA-100"),
        EBOMItem("RM-001", "Steel Sheet", 10, "kg", "mechanical", "SA-200"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["block_erp"] is False
    assert rep["status"] == "PASS"


def test_same_parent_duplicate_rows_no_cross_parent_review():
    """Repeated line under one parent is valid; must not raise cross_parent_conflict."""
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("RM-001", "Steel Sheet", 10, "kg", "mechanical", "SA-100"),
        EBOMItem("RM-001", "Steel Sheet", 10, "kg", "mechanical", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    assert not any(x["issue_type"] == "cross_parent_conflict" for x in rep["review_issues"])


def test_cross_parent_parent_key_normalizes_spacing_and_case():
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("SA-200", "Mechanical Assembly", 1, "pcs", "mechanical", "PRD-001"),
        EBOMItem("RM-001", "Steel Sheet", 10, "kg", "mechanical", "  SA-100  "),
        EBOMItem("RM-001", "Steel Sheet", 5, "kg", "mechanical", "  SA-200  "),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    rev = [x for x in rep["review_issues"] if x["issue_type"] == "cross_parent_conflict"]
    assert len(rev) == 1
    assert "SA-100" in rev[0]["reason"] and "SA-200" in rev[0]["reason"]


def test_identity_jaccard_exact_40_percent_is_review():
    """≥35% Jaccard (here 40%) with differing specs → REVIEW identity."""
    a = "a b c d M8"
    b = "a b c d e f g h M10"
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("BND-40", a, 1, "pcs", "mechanical", "SA-100"),
        EBOMItem("BND-40", b, 1, "pcs", "mechanical", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    assert any(x["issue_type"] == "identity_conflict" for x in rep["review_issues"])


def test_identity_jaccard_below_20_percent_blocks():
    """<20% Jaccard with differing specs → BLOCK identity (unless final downgrade)."""
    a = "a b M8"
    b = "a b c d e f g h i j M10"
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("BND-25", a, 1, "pcs", "mechanical", "SA-100"),
        EBOMItem("BND-25", b, 1, "pcs", "mechanical", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "BLOCKED"
    assert any(x["issue_type"] == "identity_conflict" for x in rep["blocking_issues"])


def test_validate_output_identical_on_repeated_run():
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("RM-001", "Steel Sheet", 10, "kg", "mechanical", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    r1 = validate_ebom_strict(norm)
    r2 = validate_ebom_strict(norm)
    assert r1 == r2


def test_wire_vs_cable_identity_blocks():
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("W-01", "copper wire 2mm", 1, "m", "wiring", "SA-100"),
        EBOMItem("W-01", "pvc cable 4mm", 1, "m", "wiring", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "BLOCKED"
    assert any(x["issue_type"] == "identity_conflict" for x in rep["blocking_issues"])


def test_unit_equivalent_mm_and_m_no_false_unit_conflict():
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("W-02", "Wire A", 1000, "mm", "wiring", "SA-100"),
        EBOMItem("W-02", "Wire A", 1, "m", "wiring", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    assert not any(x["issue_type"] == "unit_conflict" for x in rep["blocking_issues"])


def test_spec_m8_vs_m10_review_when_qty_unit_match():
    shared = "alfa bravo charlie delta echo foxtrot golf "
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("B-01", shared + "hex bolt M8 steel", 4, "pcs", "mechanical", "SA-100"),
        EBOMItem("B-01", shared + "hex bolt M10 steel", 4, "pcs", "mechanical", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    assert any(x["issue_type"] == "spec_conflict" for x in rep["review_issues"])


def test_same_spec_signature_different_wording_identity_review_not_block():
    """Matching strict spec (M8) + different prose → REVIEW identity, never BLOCK."""
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("P-08", "fastener hex head M8 zinc", 2, "pcs", "mechanical", "SA-100"),
        EBOMItem("P-08", "screw machine thread M8 plain", 2, "pcs", "mechanical", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    assert not any(x["issue_type"] == "identity_conflict" for x in rep["blocking_issues"])
    assert any(
        x["issue_type"] == "identity_conflict" and "matching specification" in x["reason"]
        for x in rep["review_issues"]
    )


def test_piece_and_pieces_units_not_unknown():
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("PI-01", "Washer flat", 4, "piece", "mechanical", "SA-100"),
        EBOMItem("PI-02", "Washer spring", 2, "Pieces", "mechanical", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    assert not any(x["issue_type"] == "unknown_unit" for x in rep["blocking_issues"])


def test_cm_unit_recognized():
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("LN-01", "Spacer bar", 15, "cm", "mechanical", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    assert not any(x["issue_type"] == "unknown_unit" for x in rep["blocking_issues"])


def test_ton_and_metric_ton_units_recognized():
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("RL-01", "Steel coil", 1, "metric ton", "mechanical", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    assert not any(x["issue_type"] == "unknown_unit" for x in rep["blocking_issues"])


def test_litre_and_gm_units_recognized():
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("FL-01", "Hydraulic fluid", 2, "Litre", "mechanical", "SA-100"),
        EBOMItem("WT-01", "Washer", 5, "gm", "mechanical", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    assert not any(x["issue_type"] == "unknown_unit" for x in rep["blocking_issues"])


def test_cross_domain_unit_conflict_blocks():
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("MX-01", "Same code line A", 1, "pcs", "mechanical", "SA-100"),
        EBOMItem("MX-01", "Same code line A", 0.5, "kg", "mechanical", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "BLOCKED"
    assert any(x["issue_type"] == "unit_conflict" for x in rep["blocking_issues"])


def test_spec_high_overlap_qty_mismatch_is_review_not_block():
    """High description overlap → spec_conflict REVIEW even when qty differs."""
    shared = "alfa bravo charlie delta echo foxtrot golf "
    rows = [
        EBOMItem("PRD-001", "Main Product", 1, "pcs", "mechanical", None),
        EBOMItem("SA-100", "Power Assembly", 1, "pcs", "power", "PRD-001"),
        EBOMItem("DUP-R", shared + "wire 25A", 2, "pcs", "power", "SA-100"),
        EBOMItem("DUP-R", shared + "wire 40A", 3, "pcs", "power", "SA-100"),
    ]
    norm, _ = normalize_items_strict(rows)
    rep = validate_ebom_strict(norm)
    assert rep["status"] == "PASS"
    assert any(x["issue_type"] == "spec_conflict" for x in rep["review_issues"])
    assert not any(x["issue_type"] == "spec_conflict" for x in rep["blocking_issues"])
