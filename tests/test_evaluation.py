"""tests/test_evaluation.py — Phase 3 MBOM vs manual ground truth."""
import json
from pathlib import Path

import pytest

from ebom_to_mbom import Convertor
from ebom_to_mbom.evaluation import evaluate_mbom

SAMPLE_MANUAL = Path(__file__).parent.parent / "data" / "manual_mbom_sample.json"
MANUAL_TC2 = Path(__file__).parent.parent / "data" / "manual_test_case_2.json"


def _assert_extended_keys(ev: dict) -> None:
    for k in (
        "structure_match",
        "component_match",
        "true_accuracy",
        "confidence_weighted_accuracy",
        "missing",
        "extra",
        "misplaced",
        "misplacement_count",
        "consumables_detected",
        "phantoms_detected",
        "errors",
        "system_reliability_score",
    ):
        assert k in ev


def test_perfect_match():
    system = {
        "assemblies": [
            {"code": "A1", "components": [{"item_code": "X1"}, {"item_code": "X2"}]},
            {"code": "A2", "components": [{"item_code": "Y1"}]},
        ]
    }
    manual = {
        "product": "P",
        "assemblies": [
            {"code": "A1", "components": ["X1", "X2"]},
            {"code": "A2", "components": ["Y1"]},
        ],
    }
    details = [
        {"item_code": "X1", "assembly": "A1", "confidence": 100, "reason": "r"},
        {"item_code": "X2", "assembly": "A1", "confidence": 100, "reason": "r"},
        {"item_code": "Y1", "assembly": "A2", "confidence": 100, "reason": "r"},
    ]
    ev = evaluate_mbom(system, manual, classification_details=details)
    _assert_extended_keys(ev)
    assert ev["structure_match"] == 100
    assert ev["component_match"] == 100
    assert ev["true_accuracy"] == 100
    assert ev["confidence_weighted_accuracy"] == 100
    assert ev["missing"] == []
    assert ev["extra"] == []
    assert ev["misplaced"] == []
    assert ev["misplacement_count"] == 0
    assert ev["errors"]["misplacement"] == 0
    assert 0 <= ev["system_reliability_score"] <= 100


def test_structure_partial_wrong_assembly_code():
    system = {
        "assemblies": [
            {"code": "A1", "components": [{"item_code": "X1"}]},
        ]
    }
    manual = {
        "assemblies": [
            {"code": "A1", "components": ["X1"]},
            {"code": "MISSING", "components": ["Z9"]},
        ],
    }
    ev = evaluate_mbom(system, manual)
    _assert_extended_keys(ev)
    assert ev["structure_match"] == 50
    assert ev["missing"] == ["Z9"]
    assert "X1" not in ev["missing"]
    # Z9 missing from system → true_accuracy penalized
    assert ev["true_accuracy"] < 100


def test_misplacement_detected():
    """Item in both BOMs but under different assemblies."""
    system = {
        "assemblies": [
            {"code": "A1", "components": [{"item_code": "X1"}]},
            {"code": "A2", "components": []},
        ]
    }
    manual = {
        "assemblies": [
            {"code": "A1", "components": []},
            {"code": "A2", "components": ["X1"]},
        ],
    }
    ev = evaluate_mbom(system, manual)
    assert ev["structure_match"] == 100
    assert ev["component_match"] == 0
    assert ev["true_accuracy"] == 0
    assert ev["misplacement_count"] == 1
    assert ev["misplaced"][0]["item_code"] == "X1"
    assert ev["misplaced"][0]["system"] == "A1"
    assert ev["misplaced"][0]["manual"] == "A2"
    assert ev["missing"] == []
    assert ev["extra"] == []


def test_unclassified_system_items_count_as_extra():
    system = {
        "assemblies": [{"code": "A1", "components": [{"item_code": "X1"}]}],
        "unclassified": [{"item_code": "U1"}],
    }
    manual = {"assemblies": [{"code": "A1", "components": ["X1"]}]}
    ev = evaluate_mbom(system, manual)
    assert ev["extra"] == ["U1"]
    assert ev["missing"] == []


def test_confidence_penalty_higher_conf_wrong_hurts_more():
    """Same true_accuracy; high confidence on wrong placement lowers weighted score more."""
    system = {
        "assemblies": [
            {"code": "A1", "components": [{"item_code": "X1"}]},
            {"code": "A2", "components": [{"item_code": "X2"}]},
        ]
    }
    manual = {
        "assemblies": [
            {"code": "A1", "components": ["X1", "X2"]},
            {"code": "A2", "components": []},
        ],
    }
    # X2 misplaced: system A2, manual A1
    low_conf_details = [
        {"item_code": "X1", "assembly": "A1", "confidence": 100},
        {"item_code": "X2", "assembly": "A2", "confidence": 10},
    ]
    high_conf_details = [
        {"item_code": "X1", "assembly": "A1", "confidence": 100},
        {"item_code": "X2", "assembly": "A2", "confidence": 100},
    ]
    ev_low = evaluate_mbom(system, manual, classification_details=low_conf_details)
    ev_high = evaluate_mbom(system, manual, classification_details=high_conf_details)
    assert ev_low["true_accuracy"] == ev_high["true_accuracy"] == 50
    assert ev_high["confidence_weighted_accuracy"] < ev_low["confidence_weighted_accuracy"]


@pytest.mark.skipif(not SAMPLE_MANUAL.exists(), reason="manual_mbom_sample.json missing")
def test_sample_ebom_matches_manual_sample():
    conv = Convertor()
    result = conv.convert(Path(__file__).parent.parent / "data" / "sample_ebom.csv")
    if result.status == "BLOCKED":
        assert (result.production_safety_report or {}).get("blocking_issues")
        return
    manual = json.loads(SAMPLE_MANUAL.read_text(encoding="utf-8"))
    ev = evaluate_mbom(
        result.mbom.to_dict(),
        manual,
        classification_details=result.classification_details,
    )
    assert ev["structure_match"] == 100
    assert ev["component_match"] == 100
    assert ev["true_accuracy"] == 100
    assert ev["misplacement_count"] == 0


@pytest.mark.skipif(not MANUAL_TC2.exists(), reason="manual_test_case_2.json missing")
def test_test_case_2_against_perturbed_manual():
    """Deliberately wrong manual: true_accuracy < 100 and misplacement > 0."""
    conv = Convertor()
    result = conv.convert(Path(__file__).parent.parent / "test_case_2.csv")
    manual = json.loads(MANUAL_TC2.read_text(encoding="utf-8"))
    ev = evaluate_mbom(
        result.mbom.to_dict(),
        manual,
        classification_details=result.classification_details,
    )
    assert ev["true_accuracy"] < 100
    assert ev["misplacement_count"] > 0 or len(ev.get("missing") or []) > 0 or len(ev.get("extra") or []) > 0
