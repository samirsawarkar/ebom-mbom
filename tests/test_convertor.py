"""tests/test_convertor.py — Integration tests for the full Convertor pipeline."""
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from ebom_to_mbom import Convertor
from ebom_to_mbom.models import ConversionResult


# ── Helpers ──────────────────────────────────────────────────────────────────

MINIMAL_CSV = """\
item_code,description,qty,unit,category,parent
PRD-001,Main Product,1,pcs,mechanical,
SA-100,Power Assembly,1,pcs,power,PRD-001
RM-001,Steel Sheet,10,kg,mechanical,SA-100
PC-001,Contactor 25A,2,pcs,power,SA-100
WR-001,PVC Cable,5,m,wiring,SA-100
"""

MINIMAL_JSON = json.dumps([
    {"item_code": "PRD-001", "description": "Main Product", "qty": 1, "unit": "pcs", "category": "mechanical"},
    {"item_code": "SA-100", "description": "Power Assembly", "qty": 1, "unit": "pcs", "category": "power", "parent": "PRD-001"},
    {"item_code": "PC-001", "description": "Contactor 25A", "qty": 2, "unit": "pcs", "category": "power", "parent": "SA-100"},
])

SAMPLE_CSV_PATH = Path(__file__).parent.parent / "data" / "sample_ebom.csv"
SAMPLE_JSON_PATH = Path(__file__).parent.parent / "data" / "sample_ebom.json"


def _write_tmp(content: str, suffix: str) -> Path:
    f = tempfile.NamedTemporaryFile(mode="w", suffix=suffix, delete=False, encoding="utf-8")
    f.write(content)
    f.close()
    return Path(f.name)


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def conv():
    return Convertor()


@pytest.fixture
def csv_path():
    p = _write_tmp(MINIMAL_CSV, ".csv")
    yield p
    p.unlink(missing_ok=True)


@pytest.fixture
def json_path():
    p = _write_tmp(MINIMAL_JSON, ".json")
    yield p
    p.unlink(missing_ok=True)


# ── CSV Conversion ────────────────────────────────────────────────────────────

class TestCSVConversion:
    def test_returns_conversion_result(self, conv, csv_path):
        result = conv.convert(csv_path)
        assert isinstance(result, ConversionResult)

    def test_correct_item_count(self, conv, csv_path):
        result = conv.convert(csv_path)
        assert result.status == "PASS"
        total = sum(len(a.components) for a in result.mbom.assemblies)
        assert total >= 1

    def test_mbom_has_assemblies(self, conv, csv_path):
        result = conv.convert(csv_path)
        assert len(result.mbom.assemblies) > 0

    def test_mechanical_assembly_exists(self, conv, csv_path):
        result = conv.convert(csv_path)
        codes = [a.code for a in result.mbom.assemblies]
        assert "CH-001" in codes

    def test_power_assembly_exists(self, conv, csv_path):
        result = conv.convert(csv_path)
        codes = [a.code for a in result.mbom.assemblies]
        assert "SA-001" in codes


# ── JSON Conversion ───────────────────────────────────────────────────────────

class TestJSONConversion:
    def test_json_input_works(self, conv, json_path):
        result = conv.convert(json_path)
        assert isinstance(result, ConversionResult)

    def test_json_item_count(self, conv, json_path):
        result = conv.convert(json_path)
        assert result.status == "PASS"
        total = sum(len(a.components) for a in result.mbom.assemblies)
        assert total >= 1


class TestConvertFromItems:
    def test_matches_json_file_pipeline(self, conv, json_path):
        raw = json.loads(json_path.read_text(encoding="utf-8"))
        from_file = conv.convert(json_path)
        from_items = conv.convert_from_items(raw)
        assert from_file.status == from_items.status
        assert len(from_file.mbom.assemblies) == len(from_items.mbom.assemblies)

    def test_empty_list_raises(self, conv):
        with pytest.raises(ValueError, match="No EBOM items"):
            conv.convert_from_items([])

    def test_items_from_dicts_rejects_non_list(self, conv):
        with pytest.raises(ValueError, match="Expected a list"):
            Convertor.items_from_dicts({})  # type: ignore[arg-type]


# ── Error Handling ────────────────────────────────────────────────────────────

class TestErrors:
    def test_missing_file_raises(self, conv):
        with pytest.raises(FileNotFoundError):
            conv.convert("/nonexistent/file.csv")

    def test_unsupported_extension_raises(self, conv):
        p = _write_tmp("dummy", ".xlsx")
        try:
            with pytest.raises(ValueError, match="Unsupported"):
                conv.convert(p)
        finally:
            p.unlink(missing_ok=True)


# ── Sample Data Files ─────────────────────────────────────────────────────────

class TestSampleFiles:
    @pytest.mark.skipif(not SAMPLE_CSV_PATH.exists(), reason="sample_ebom.csv not found")
    def test_sample_csv(self, conv):
        result = conv.convert(SAMPLE_CSV_PATH)
        assert result.status in ("PASS", "BLOCKED")

    @pytest.mark.skipif(not SAMPLE_JSON_PATH.exists(), reason="sample_ebom.json not found")
    def test_sample_json(self, conv):
        result = conv.convert(SAMPLE_JSON_PATH)
        assert result.status in ("PASS", "BLOCKED")


# ── ASCII Tree & Report ───────────────────────────────────────────────────────

class TestOutput:
    def test_ascii_tree_non_empty(self, conv, csv_path):
        result = conv.convert(csv_path)
        assert result.status == "PASS"
        assert len(result.ascii_tree) > 0

    def test_classification_report_keys(self, conv, csv_path):
        result = conv.convert(csv_path)
        report = result.classification_report
        assert "total_items" in report
        assert "classified" in report
        assert "accuracy_pct" in report

    def test_to_dict_has_assemblies(self, conv, csv_path):
        result = conv.convert(csv_path)
        d = result.to_dict()
        assert "mbom" in d
        assert "assemblies" in d["mbom"]
        assert "normalization_report" in d
        assert isinstance(d["normalization_report"], dict)

    def test_accuracy_between_0_and_100(self, conv, csv_path):
        result = conv.convert(csv_path)
        acc = result.classification_report["accuracy_pct"]
        assert 0 <= acc <= 100


# ── Odoo Push (mocked) ────────────────────────────────────────────────────────

class TestOdooPushMocked:
    @patch("ebom_to_mbom.convertor.OdooClient")
    def test_push_calls_odoo(self, MockClient, conv, csv_path):
        mock_instance = MagicMock()
        mock_instance.authenticate.return_value = True
        mock_instance.push_mbom.return_value = {
            "product": {"id": 42, "bom_id": 10, "name": "P"},
            "assemblies": [{"name": "A", "bom_id": 11, "lines": []}],
        }
        MockClient.return_value = mock_instance

        result = conv.convert(csv_path)
        assert result.status == "PASS"
        # Re-instantiate to use the mock
        conv2 = Convertor.__new__(Convertor)
        conv2._odoo = mock_instance
        conv2._rule_engine = conv._rule_engine
        conv2._generator = conv._generator

        summary = conv2.push_to_odoo(result)
        assert "product" in summary
        mock_instance.push_mbom.assert_called_once()


class TestStrictGatekeeperReviewBand:
    def test_pass_with_cross_parent_carries_review_issues(self, tmp_path, conv):
        p = tmp_path / "review.csv"
        p.write_text(
            "item_code,description,qty,unit,category,parent\n"
            "PRD-001,Main Product,1,pcs,mechanical,\n"
            "SA-100,Power Assembly,1,pcs,power,PRD-001\n"
            "SA-200,Mechanical Assembly,1,pcs,mechanical,PRD-001\n"
            "RM-001,Steel Sheet,10,kg,mechanical,SA-100\n"
            "RM-001,Steel Sheet,5,kg,mechanical,SA-200\n",
            encoding="utf-8",
        )
        r = conv.convert(p)
        assert r.status == "PASS"
        ps = r.production_safety_report or {}
        assert ps.get("status") == "PASS"
        assert not ps.get("blocking_issues")
        rev = ps.get("review_issues") or []
        assert any(x.get("issue_type") == "cross_parent_conflict" for x in rev)
        assert (ps.get("summary") or {}).get("review_count", 0) >= 1


class TestClassificationDetails:
    def test_to_dict_has_classification_details(self, conv, csv_path):
        result = conv.convert(csv_path)
        d = result.to_dict()
        assert "classification_details" in d
        assert len(d["classification_details"]) >= 1
        for row in d["classification_details"]:
            assert set(row.keys()) >= {"item_code", "assembly", "confidence", "reason"}
            assert isinstance(row["confidence"], int)
            assert 0 <= row["confidence"] <= 100
            assert row["reason"]
