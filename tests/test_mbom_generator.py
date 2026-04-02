"""tests/test_mbom_generator.py"""
import pytest
from ebom_to_mbom.models import ClassifiedItem, EBOMItem
from ebom_to_mbom.mbom_generator import MBOMGenerator


def _classified(code: str, desc: str, asm_code: str, asm_name: str, qty: float = 1.0) -> ClassifiedItem:
    item = EBOMItem(item_code=code, description=desc, qty=qty, unit="pcs", category="")
    return ClassifiedItem(item=item, assembly_code=asm_code, assembly_name=asm_name)


@pytest.fixture
def generator():
    return MBOMGenerator()


@pytest.fixture
def sample_classified():
    return [
        _classified("RM-001", "Steel Sheet", "CH-001", "Chassis & Housing", 45.0),
        _classified("RM-002", "Motor", "CH-001", "Chassis & Housing", 1.0),
        _classified("PC-001", "Contactor", "SA-001", "Power & Electrical", 2.0),
        _classified("PC-002", "MCB 10A", "SA-001", "Power & Electrical", 4.0),
        _classified("PY-001", "MOSFET", "SA-002", "Control & Sensing", 12.0),
        _classified("CM-001", "Fan 120mm", "CM-001", "Cooling Module", 1.0),
    ]


class TestMBOMGeneration:
    def test_generates_mbom_tree(self, generator, sample_classified):
        mbom = generator.generate(sample_classified)
        assert mbom is not None

    def test_product_code_set(self, generator, sample_classified):
        mbom = generator.generate(sample_classified)
        assert mbom.product_code != ""

    def test_correct_assembly_count(self, generator, sample_classified):
        mbom = generator.generate(sample_classified)
        assert len(mbom.assemblies) == 4

    def test_assembly_names_present(self, generator, sample_classified):
        mbom = generator.generate(sample_classified)
        names = {a.name for a in mbom.assemblies}
        assert "Chassis & Housing" in names
        assert "Power & Electrical" in names

    def test_components_in_correct_assembly(self, generator, sample_classified):
        mbom = generator.generate(sample_classified)
        ch = next((a for a in mbom.assemblies if a.code == "CH-001"), None)
        assert ch is not None
        codes = [c.item_code for c in ch.components]
        assert "RM-001" in codes
        assert "RM-002" in codes

    def test_total_component_count(self, generator, sample_classified):
        mbom = generator.generate(sample_classified)
        total = sum(len(a.components) for a in mbom.assemblies)
        assert total == len(sample_classified)

    def test_cooling_assembly_has_fan(self, generator, sample_classified):
        mbom = generator.generate(sample_classified)
        cm = next((a for a in mbom.assemblies if a.code == "CM-001"), None)
        assert cm is not None
        assert any(c.item_code == "CM-001" for c in cm.components)


class TestASCIITree:
    def test_ascii_tree_is_string(self, generator, sample_classified):
        mbom = generator.generate(sample_classified)
        tree = mbom.ascii_tree
        assert isinstance(tree, str)
        assert len(tree) > 0

    def test_tree_contains_product(self, generator, sample_classified):
        mbom = generator.generate(sample_classified)
        tree = mbom.ascii_tree
        assert mbom.product_code in tree

    def test_tree_shows_assembly(self, generator, sample_classified):
        mbom = generator.generate(sample_classified)
        tree = mbom.ascii_tree
        assert "CH-001" in tree or "Chassis" in tree


class TestSummary:
    def test_summary_total_assemblies(self, generator, sample_classified):
        mbom = generator.generate(sample_classified)
        assert mbom.mbom.summary["total_assemblies"] == 4

    def test_summary_total_components(self, generator, sample_classified):
        mbom = generator.generate(sample_classified)
        assert mbom.mbom.summary["total_components"] == len(sample_classified)

    def test_to_dict_keys(self, generator, sample_classified):
        mbom = generator.generate(sample_classified)
        d = mbom.mbom.to_dict()
        assert "product_code" in d
        assert "assemblies" in d
        assert "summary" in d


class TestEdgeCases:
    def test_empty_list(self, generator):
        mbom = generator.generate([])
        assert len(mbom.assemblies) == 0

    def test_single_item(self, generator):
        items = [_classified("A-001", "Only Item", "CH-001", "Chassis & Housing")]
        mbom = generator.generate(items)
        assert len(mbom.assemblies) == 1


class TestHierarchy:
    def test_hierarchy_nested_by_parent(self, generator):
        items = [
            ClassifiedItem(
                EBOMItem("SA-002", "Control Panel Assembly", 1, "unit", "", parent="FINAL"),
                "CH-001",
                "Chassis & Housing",
            ),
            ClassifiedItem(
                EBOMItem("PC-001", "Contactor 63A", 2, "units", "power", parent="SA-002"),
                "SA-001",
                "Power & Electrical",
            ),
        ]
        gr = generator.generate(items)
        assert len(gr.mbom.hierarchy) == 1
        root = gr.mbom.hierarchy[0]
        assert root.item.item_code == "SA-002"
        assert len(root.children) == 1
        assert root.children[0].item.item_code == "PC-001"

    def test_to_dict_includes_hierarchy(self, generator, sample_classified):
        gr = generator.generate(sample_classified)
        d = gr.mbom.to_dict()
        assert "hierarchy" in d
        assert len(d["hierarchy"]) == len(sample_classified)
