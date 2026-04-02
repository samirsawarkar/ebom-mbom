"""Deterministic conflict resolution after normalization."""
from ebom_to_mbom.conflict_resolution import resolve_conflicts
from ebom_to_mbom.models import EBOMItem
from ebom_to_mbom.normalization import normalize_items


def test_rm020_unit_split_and_bolt_disambiguate():
    items = [
        EBOMItem("RM-020", "Bolt M8", 10, "pcs", "", "SA-103"),
        EBOMItem("RM-020", "Bolt M8 Hex", 0.01, "ton", "mechanical", "SA-103"),
        EBOMItem("RM-020", "Bolt M10", 10, "pcs", "", "SA-103"),
    ]
    out, nr = normalize_items(items)
    assert nr["conflicts"]
    resolved, rep = resolve_conflicts(out, nr)
    codes = sorted({x.item_code for x in resolved})
    assert any("U_PCS" in c for c in codes)
    assert any("U_KG" in c for c in codes)
    assert all(x.original_item_code == "RM-020" or x.item_code.startswith("RM-020") for x in resolved)
    assert rep["unresolved"] == []
    assert rep["resolved"]


def test_rm030_semantic_grease_oil():
    items = [
        EBOMItem("RM-030", "Industrial Grease", 1, "L", "", "SA-102"),
        EBOMItem("RM-030", "Lubrication Oil", 999, "ml", "mechanical", "SA-102"),
    ]
    out, nr = normalize_items(items)
    res, rep = resolve_conflicts(out, nr)
    codes = {x.item_code for x in res}
    assert any("GREASE" in c for c in codes)
    assert any("OIL" in c for c in codes)
    assert not any(c == "RM-030" for c in codes)


def test_parent_split_when_similar():
    items = [
        EBOMItem("X-100", "Same Desc Line", 1, "pcs", "", "SA-A"),
        EBOMItem("X-100", "Same Desc Line", 1, "pcs", "", "SA-B"),
    ]
    out, nr = normalize_items(items)
    res, rep = resolve_conflicts(out, nr)
    assert len(rep.get("unresolved", [])) == 0
    parents_suffix = {"SA_A", "SA_B"}
    assert {x.item_code for x in res} == {"X-100__P_SA_A", "X-100__P_SA_B"}
