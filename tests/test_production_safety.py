"""Production safety layer — post-classification, pre-MBOM."""
from ebom_to_mbom.models import ClassifiedItem, EBOMItem
from ebom_to_mbom.production_safety import (
    apply_production_safety,
    compute_minimal_blocking_blockers,
    export_audit_json,
    finalize_blocking_reasons_v24,
    post_resolution_validation,
)


def _ci(
    code: str,
    desc: str,
    qty: float,
    unit: str,
    parent,
    asm: str = "SA-001",
    category: str = "mechanical",
) -> ClassifiedItem:
    return ClassifiedItem(
        item=EBOMItem(code, desc, qty, unit, category, parent),
        assembly_code=asm,
        assembly_name="Test",
        confidence=90,
        reason="test",
    )


def test_non_material_excluded_not_in_safe_list():
    rows = [
        _ci("INT-001", "Internal ref", 1, "pcs", None),
        _ci("RM-001", "Steel plate", 1, "kg", None),
    ]
    safe, rep = apply_production_safety(rows)
    assert len(safe) == 1
    assert safe[0].item_code == "RM-001"
    assert len(rep["excluded_non_material"]) == 1
    assert rep["excluded_non_material"][0]["non_material"] is True


def test_duplicate_same_parent_same_spec_merged():
    rows = [
        _ci("X-1", "Bolt M8", 5, "pcs", None),
        _ci("X-1", "Bolt M8 hex", 5, "pcs", None),
    ]
    safe, rep = apply_production_safety(rows)
    assert len(safe) == 1
    assert safe[0].item.qty == 5
    assert safe[0].item.merge_type == "dedupe_max"
    assert any("duplicate_merged" in d for d in rep["decisions"])


def test_export_audit_json_roundtrip():
    rows = [_ci("A", "Bolt M6", 1, "pcs", None)]
    _, rep = apply_production_safety(rows)
    s = export_audit_json(rep)
    assert "normalization_summary" in s
    assert "safety_steps" in s


def test_qty_conflict_when_variance_over_20_percent():
    rows = [
        _ci("Y", "Nut M8", 10, "pcs", None),
        _ci("Y", "Nut M8 hex", 50, "pcs", None),
    ]
    safe, rep = apply_production_safety(rows)
    assert safe == []
    assert any(q.get("reason") == "qty_conflict" for q in rep["quarantined"])
    assert any(x.get("reason") == "qty_conflict" for x in rep["blocking_reasons"])


def test_invalid_parent_root_not_cascade_drop():
    rows = [_ci("CHILD", "Bolt M8", 1, "pcs", None, category="mechanical")]
    rows[0].item.parent = "MISSING-ASM"
    safe, rep = apply_production_safety(rows)
    safe2, post = post_resolution_validation(safe)
    assert len(safe2) == 1
    assert safe2[0].item_code == "CHILD"
    inv = next(
        x
        for x in post["blocking_reasons"]
        if x.get("reason") == "invalid_parent" and x.get("item_code") == "MISSING-ASM"
    )
    assert inv.get("impacted_rows_count") == 1
    assert inv.get("effort_score") == 2
    assert inv.get("quick_win") is True
    assert inv.get("ui_hint") == "Quick fix"
    assert "dependent row" in inv.get("recommended_action", "").lower()
    assert inv.get("what_to_do") == inv.get("recommended_action")
    assert inv.get("suggested_fix_preview")
    assert post["fix_this_first"] is not None
    assert post["fix_order"] == post["blocking_reasons"]
    assert post["quick_fix_order"][0]["reason"] == "invalid_parent"
    assert post["block_erp"] is True
    qu = post["quarantined"]
    assert any(q.get("reason") == "invalid_parent" for q in qu)
    assert any(q.get("reason") == "parent_unresolved" for q in qu)


def test_unassigned_parent_maps_to_final():
    rows = [_ci("X", "Bolt M8", 1, "pcs", None, category="mechanical")]
    rows[0].item.parent = "UNASSIGNED"
    safe, rep = apply_production_safety(rows)
    safe2, post = post_resolution_validation(safe)
    assert safe2[0].item.parent is None
    assert any("auto_parent_assigned:FINAL" in d for d in post["decisions"])
    assert post["block_erp"] is False


def test_ns_medium_under_final_parent():
    rows = [_ci("PART__NS", "Wire cable copper", 1, "m", None)]
    safe, rep = apply_production_safety(rows)
    assert safe == []
    assert rep["block_erp"] is False
    assert rep["blocking_reasons"] == []


def test_ns_high_when_under_assembly_parent():
    rows = [_ci("PART__NS", "Wire cable copper", 1, "m", None)]
    rows[0].item.parent = "SA-100"
    safe, rep = apply_production_safety(rows)
    assert safe == []
    assert rep["block_erp"] is True
    assert any(x.get("reason") == "unresolved_namespace" for x in rep["blocking_reasons"])


def test_blocking_reasons_sorted_unique():
    rows = [
        _ci("Z", "Bolt M8", 1, "pcs", None),
        _ci("Z", "Nut M8", 1, "pcs", None),
    ]
    rows[1].item.parent = rows[0].item.parent
    _, rep = apply_production_safety(rows)
    br = rep.get("blocking_reasons") or []
    keys = [(x.get("item_code"), x.get("reason")) for x in br]
    assert len(keys) == len(set(keys))
    assert keys == sorted(keys)


def test_v23_priority_keeps_highest_blocker_per_item_code():
    raw = [
        {"item_code": "X", "reason": "quantity_drift", "severity": "HIGH"},
        {"item_code": "X", "reason": "spec_conflict", "severity": "HIGH"},
    ]
    m = compute_minimal_blocking_blockers(raw, None)
    assert len(m) == 1
    assert m[0]["reason"] == "spec_conflict"
    assert m[0]["impacted_rows_count"] == 1


def test_v23_duplicate_reason_merges_impacted_count():
    raw = [
        {"item_code": "X", "reason": "qty_conflict", "severity": "HIGH"},
        {"item_code": "X", "reason": "qty_conflict", "severity": "HIGH"},
    ]
    m = compute_minimal_blocking_blockers(raw, None)
    assert len(m) == 1
    assert m[0]["impacted_rows_count"] == 2


def test_quantity_anomaly_skipped_when_only_one_qty_value():
    rows = [_ci("BIG", "Bolt M8", 5000, "pcs", None)]
    safe, rep = apply_production_safety(rows)
    assert len(safe) == 1
    assert not any(q.get("reason") == "quantity_anomaly" for q in rep["quarantined"])


def test_v25_quick_fix_order_sorts_by_effort_before_priority():
    """spec_conflict wins priority order; invalid_parent wins quick_fix (lower effort)."""
    minimal = [
        {"item_code": "ROOT", "reason": "spec_conflict", "impacted_rows_count": 1, "severity": "HIGH"},
        {"item_code": "MISS", "reason": "invalid_parent", "impacted_rows_count": 1, "severity": "HIGH"},
    ]
    qu = [
        {
            "item_code": "MISS",
            "reason": "invalid_parent",
            "severity": "HIGH",
            "synthetic": True,
        },
        {
            "item_code": "CH",
            "reason": "parent_unresolved",
            "severity": "MEDIUM",
            "parent": "MISS",
        },
    ]
    fix_order, _, _, quick_fix = finalize_blocking_reasons_v24(minimal, qu, None)
    assert fix_order[0]["item_code"] == "ROOT"
    assert quick_fix[0]["item_code"] == "MISS"
    assert quick_fix[0]["effort_score"] == 2
    assert quick_fix[-1]["effort_score"] == 4


def test_type_tag_family_overlap_skips_drift():
    item = EBOMItem(
        "P",
        "Nut M8 hex",
        1,
        "pcs",
        "mechanical",
        None,
        original_type_tags=("bolt",),
    )
    rows = [
        ClassifiedItem(
            item=item,
            assembly_code="SA-001",
            assembly_name="Test",
            confidence=90,
            reason="test",
        )
    ]
    safe, rep = apply_production_safety(rows)
    assert len(safe) == 1
    assert not any(q.get("reason") == "type_tag_drift" for q in rep["quarantined"])
