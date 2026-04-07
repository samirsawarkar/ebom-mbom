"""Strict gatekeeper mode: violations block pipeline immediately."""
from pathlib import Path

import pytest

from ebom_to_mbom import Convertor
from ebom_to_mbom.models import EBOMItem
from ebom_to_mbom.rule_engine import RuleEngine


def test_clean_run_success_status(tmp_path):
    p = tmp_path / "ok.csv"
    p.write_text(
        "item_code,description,qty,unit,category,parent\n"
        "PRD-001,Main Product,1,pcs,mechanical,\n"
        "SA-001,Sub Assembly,1,pcs,power,PRD-001\n"
        "RM-001,Steel Sheet,10,kg,mechanical,SA-001\n",
        encoding="utf-8",
    )
    r = Convertor().convert(p)
    assert r.status == "PASS"
    assert (r.production_safety_report or {}).get("status") == "PASS"


def test_missing_item_code_blocks(tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text(
        "item_code,description,qty,unit,category\n"
        ",No code row,1,pcs,mechanical\n"
        "RM-001,Steel Sheet,10,kg,mechanical\n",
        encoding="utf-8",
    )
    r = Convertor().convert(p)
    assert r.status == "BLOCKED"
    issues = (r.production_safety_report or {}).get("blocking_issues") or []
    miss = [x for x in issues if x.get("issue_type") == "missing_item_code"]
    assert miss
    assert "BOM position" in (miss[0].get("reason") or "")
    assert "No code row" in (miss[0].get("reason") or "")


def test_csv_accepts_part_number_column_alias(tmp_path):
    p = tmp_path / "alias.csv"
    p.write_text(
        "part_number,description,qty,unit,category,parent\n"
        "PRD-001,Main Product,1,pcs,mechanical,\n"
        "SA-001,Sub Assembly,1,pcs,power,PRD-001\n"
        "RM-001,Steel Sheet,10,kg,mechanical,SA-001\n",
        encoding="utf-8",
    )
    r = Convertor().convert(p)
    assert r.status == "PASS"


def test_unclassifiable_quarantined():
    eng = RuleEngine()
    good = EBOMItem("RM-001", "Steel", 1, "pcs", "mechanical", None)
    bad = EBOMItem("ZZZ", "xyzzy nonsense phrase", 1, "pcs", "", None)
    assert eng.process_one(good).assembly_code
    with pytest.raises(ValueError):
        eng.process_one(bad)


def test_convert_from_items_blocks():
    r = Convertor().convert_from_items(
        [
            {"item_code": "", "description": "x", "qty": 1, "unit": "pcs"},
            {"item_code": "PC-001", "description": "Contactor 25A", "qty": 1, "unit": "pcs", "category": "power"},
        ]
    )
    assert r.status == "BLOCKED"
    issues = (r.production_safety_report or {}).get("blocking_issues") or []
    assert any(x.get("issue_type") == "missing_item_code" for x in issues)


def test_to_dict_includes_strict_gatekeeper_fields(tmp_path):
    p = tmp_path / "m.csv"
    p.write_text(
        "item_code,description,qty,unit,category\n"
        ",bad,1,pcs,mechanical\n",
        encoding="utf-8",
    )
    d = Convertor().convert(p).to_dict()
    assert d["status"] == "BLOCKED"
    ps = d.get("production_safety_report") or {}
    assert ps.get("status") == "BLOCKED"
    assert isinstance(ps.get("blocking_issues"), list)
    assert isinstance(ps.get("review_issues"), list)
