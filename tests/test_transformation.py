"""tests/test_transformation.py — Phase 2 tagging (phantom / consumable)."""
import pytest

from ebom_to_mbom.models import ClassifiedItem, EBOMItem
from ebom_to_mbom.rule_engine import RuleEngine
from ebom_to_mbom.transformation import transform_items


@pytest.fixture
def engine():
    return RuleEngine()


def _classified_from(engine, code: str, desc: str, category: str = "") -> ClassifiedItem:
    item = EBOMItem(item_code=code, description=desc, qty=1, unit="pcs", category=category)
    return engine.classify(item)


def test_consumable_tags_reason_and_flag(engine):
    # Strong match on "bolt" if exists — use category to fix assembly
    ci = _classified_from(engine, "B-1", "Hex bolt with anti-seize grease", "mechanical")
    assert ci.is_consumable is False
    transform_items([ci])
    assert ci.is_consumable is True
    assert "consumable detected" in ci.reason
    assert "grease" in ci.reason.lower() or "category match" in ci.reason


def test_phantom_tags_reason_and_flag(engine):
    ci = _classified_from(engine, "K-1", "Mounting hardware kit M6", "mechanical")
    assert ci.is_phantom is False
    transform_items([ci])
    assert ci.is_phantom is True
    assert "phantom detected" in ci.reason


def test_both_tags_consumable_then_phantom_in_reason(engine):
    ci = _classified_from(engine, "X-1", "Paint touch-up kit 50ml", "mechanical")
    transform_items([ci])
    assert ci.is_consumable is True
    assert ci.is_phantom is True
    assert ci.reason.index("consumable detected") < ci.reason.index("phantom detected")


def test_missing_transformations_block_no_op(engine):
    ci = _classified_from(engine, "R-1", "Plain steel", "mechanical")
    orig_reason = ci.reason
    transform_items([ci], rules={"assembly_order": [], "assemblies": {}, "category_map": {}, "keywords": {}})
    assert ci.reason == orig_reason
    assert ci.is_phantom is False
    assert ci.is_consumable is False


def test_convertor_pipeline_includes_transform(tmp_path):
    from ebom_to_mbom import Convertor

    csv = """item_code,description,qty,unit,category
P-001,Primer paint spray,1,pcs,mechanical
"""
    p = tmp_path / "t.csv"
    p.write_text(csv, encoding="utf-8")
    r = Convertor().convert(p)
    row = next(x for x in r.classification_details if x["item_code"] == "P-001")
    assert row.get("is_consumable") is None


def test_phantom_collapse_reparents_children_and_removes_phantom():
    """EBOM children of phantom adopt phantom's parent; phantom row dropped."""
    rows = [
        ClassifiedItem(
            item=EBOMItem("SA-001", "Pump Assembly kit", 1, "unit", "", parent="FINAL"),
            assembly_code="CH-001",
            assembly_name="Chassis & Housing",
        ),
        ClassifiedItem(
            item=EBOMItem("RM-020", "Bolt M8", 10, "units", "", parent="SA-001"),
            assembly_code="CH-001",
            assembly_name="Chassis & Housing",
        ),
    ]
    transform_items(rows)
    assert len(rows) == 1
    assert rows[0].item_code == "RM-020"
    assert rows[0].item.parent == "FINAL"
    assert rows[0].is_phantom is False
    assert "reparented_phantom_collapse" in rows[0].transformation_applied


def test_phantom_collapse_nested_deepest_first():
    rules = {
        "transformations": {"phantom_keywords": ["kit"], "consumable_keywords": []},
        "assembly_order": [],
        "assemblies": {},
        "category_map": {},
        "keywords": {},
    }
    rows = [
        ClassifiedItem(
            item=EBOMItem("OUT", "outer kit", 1, "pcs", "", "FINAL"),
            assembly_code="CH-001",
            assembly_name="C",
        ),
        ClassifiedItem(
            item=EBOMItem("INN", "inner kit", 1, "pcs", "", "OUT"),
            assembly_code="CH-001",
            assembly_name="C",
        ),
        ClassifiedItem(
            item=EBOMItem("LEAF", "part", 1, "pcs", "", "INN"),
            assembly_code="CH-001",
            assembly_name="C",
        ),
    ]
    transform_items(rows, rules=rules)
    codes = {r.item_code for r in rows}
    assert "OUT" not in codes and "INN" not in codes
    assert codes == {"LEAF"}
    assert rows[0].item.parent == "FINAL"


def test_phantom_no_children_removed():
    rows = [
        ClassifiedItem(
            item=EBOMItem("SA-001", "Spare hardware kit", 1, "pcs", "", "FINAL"),
            assembly_code="CH-001",
            assembly_name="C",
        ),
    ]
    transform_items(rows)
    assert rows == []
