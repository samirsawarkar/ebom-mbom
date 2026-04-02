"""Pre-resolution quantity gate: entire item_code removed if any row has qty <= 0."""
from ebom_to_mbom.models import EBOMItem
from ebom_to_mbom.production_safety import quantity_safety_check_items


def test_invalid_qty_rows_removed_valid_rows_kept():
    items = [
        EBOMItem("A", "ok", 1, "pcs", "mechanical", None),
        EBOMItem("B", "bad", 0, "pcs", "mechanical", None),
        EBOMItem("B", "also", 5, "pcs", "mechanical", None),
    ]
    out, rep = quantity_safety_check_items(items)
    codes = {x.item_code for x in out}
    assert codes == {"A", "B"}
    assert len(out) == 2
    assert rep["block_erp"] is True
    assert len(rep["quarantined"]) == 1
    assert rep["quarantined"][0]["item_code"] == "B"
    assert rep.get("removed_codes") == []


def test_negative_qty_quarantines_code():
    items = [
        EBOMItem("X", "n", -1, "pcs", "", None),
    ]
    out, rep = quantity_safety_check_items(items)
    assert out == []
    assert rep["quarantined"][0]["reason"] == "invalid_quantity"
