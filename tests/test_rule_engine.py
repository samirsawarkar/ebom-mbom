"""tests/test_rule_engine.py"""
import pytest
from ebom_to_mbom.models import EBOMItem
from ebom_to_mbom.rule_engine import RuleEngine


@pytest.fixture
def engine():
    return RuleEngine()


def _item(code: str, desc: str, category: str = "") -> EBOMItem:
    return EBOMItem(item_code=code, description=desc, qty=1, unit="pcs", category=category)


class TestCategoryMapping:
    def test_mechanical_to_ch001(self, engine):
        item = _item("RM-001", "Steel Sheet", "mechanical")
        assert engine.classify(item).assembly_code == "CH-001"

    def test_power_to_sa001(self, engine):
        item = _item("PC-001", "Contactor", "power")
        assert engine.classify(item).assembly_code == "SA-001"

    def test_power_electronics_to_sa002(self, engine):
        item = _item("PY-001", "MOSFET", "power_electronics")
        assert engine.classify(item).assembly_code == "SA-002"

    def test_control_to_sa002(self, engine):
        item = _item("C-001", "PLC", "control")
        assert engine.classify(item).assembly_code == "SA-002"

    def test_wiring_to_sa001(self, engine):
        item = _item("WR-001", "Cable Red", "wiring")
        assert engine.classify(item).assembly_code == "SA-001"

    def test_enclosure_to_ch001(self, engine):
        item = _item("EN-001", "Metal Box", "enclosure")
        assert engine.classify(item).assembly_code == "CH-001"


class TestStrongKeyword:
    def test_steel_token(self, engine):
        item = _item("X-001", "Cold Rolled Steel Sheet")
        assert engine.classify(item).assembly_code == "CH-001"

    def test_plc_token(self, engine):
        item = _item("X-002", "Siemens PLC S7-1200")
        assert engine.classify(item).assembly_code == "SA-002"

    def test_mosfet_token(self, engine):
        item = _item("X-003", "N-Channel MOSFET IRF540")
        assert engine.classify(item).assembly_code == "SA-002"

    def test_cable_substring_partial_if_needed(self, engine):
        item = _item("X-004", "PVC Cable 2.5mm2 Black")
        assert engine.classify(item).assembly_code == "SA-001"


class TestPartialKeyword:
    def test_steel_substring_in_compound_word(self, engine):
        """When token 'steel' is not isolated, partial substring can still match."""
        item = _item("X-005", "Supersteelplate 2mm")
        assert engine.classify(item).assembly_code == "CH-001"


class TestUnclassifiedRaises:
    def test_unknown_raises(self, engine):
        item = _item("U-001", "Mystery Item XYZ")
        with pytest.raises(ValueError, match="Unclassified item"):
            engine.classify(item)

    def test_empty_description_raises(self, engine):
        item = _item("U-002", "")
        with pytest.raises(ValueError, match="Unclassified item"):
            engine.classify(item)


class TestProcessAll:
    def test_process_all_raises_if_any_unclassified(self, engine):
        items = [
            _item("A-001", "Steel Sheet", "mechanical"),
            _item("B-001", "Totally Unknown SKU Name"),
        ]
        with pytest.raises(ValueError, match="Unclassified"):
            engine.process_all(items)

    def test_classification_report_all_green(self, engine):
        items = [
            _item("A-001", "Steel Sheet", "mechanical"),
            _item("B-001", "PLC Unit", "control"),
        ]
        classified = engine.process_all(items)
        report = engine.classification_report(classified)
        assert report["total_items"] == 2
        assert report["classified"] == 2
        assert report["unclassified"] == 0
        assert report["accuracy_pct"] == 100.0

class TestInstrumentation:
    """Phase 1: confidence + reason (no classification behavior change)."""

    def test_category_confidence_band(self, engine):
        item = _item("RM-001", "Steel Sheet", "mechanical")
        c = engine.classify(item)
        assert c.confidence == 87
        assert 85 <= c.confidence <= 90
        assert c.reason == "category match: mechanical"

    def test_strong_keyword_confidence_band(self, engine):
        item = _item("X-001", "Cold Rolled Steel Sheet")
        c = engine.classify(item)
        assert c.confidence == 92
        assert 90 <= c.confidence <= 95
        assert "strong keyword match" in c.reason
        # First CH-001 keyword hit wins (e.g. "sheet" before "steel")
        assert "sheet" in c.reason.lower() or "steel" in c.reason.lower()

    def test_partial_keyword_confidence_band(self, engine):
        item = _item("X-005", "Supersteelplate 2mm")
        c = engine.classify(item)
        assert c.confidence == 68
        assert 60 <= c.confidence <= 75
        assert "partial keyword match" in c.reason
