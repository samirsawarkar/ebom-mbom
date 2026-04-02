"""ERP pre-push validation."""
from ebom_to_mbom.erp_validation import validate_mbom_for_erp
from ebom_to_mbom.models import ClassifiedItem, EBOMItem, MBOMTree


def test_clean_bom_passes():
    ci = ClassifiedItem(
        item=EBOMItem("RM-001", "Part", 1, "pcs", "", None),
        assembly_code="CH-001",
        assembly_name="M",
    )
    m = MBOMTree(product_code="P", product_name="P")
    ok, errs, _ = validate_mbom_for_erp(m, [ci])
    assert ok and errs == []


def test_duplicate_same_parent_allowed():
    a = ClassifiedItem(
        item=EBOMItem("DUP", "A", 1, "pcs", "", None),
        assembly_code="CH-001",
        assembly_name="M",
    )
    b = ClassifiedItem(
        item=EBOMItem("DUP", "B", 1, "pcs", "", None),
        assembly_code="CH-001",
        assembly_name="M",
    )
    m = MBOMTree(product_code="P", product_name="P")
    ok, errs, _ = validate_mbom_for_erp(m, [a, b])
    assert ok and errs == []


def test_non_positive_qty_fails():
    ci = ClassifiedItem(
        item=EBOMItem("BAD", "x", 0, "pcs", "", None),
        assembly_code="CH-001",
        assembly_name="M",
    )
    m = MBOMTree(product_code="P", product_name="P")
    ok, errs, _ = validate_mbom_for_erp(m, [ci])
    assert not ok
