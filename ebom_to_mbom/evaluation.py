"""
ebom_to_mbom/evaluation.py
Phase 3 — compare system MBOM (from MBOMTree.to_dict()) vs manual ground-truth JSON.
Optional; does not affect conversion pipeline.

Extended metrics: misplacement, true_accuracy, confidence-weighted score, transformation counts.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Set, Tuple


def _codes_from_component_row(c: Any) -> str | None:
    if isinstance(c, dict):
        raw = c.get("item_code")
    else:
        raw = c
    if raw is None:
        return None
    s = str(raw).strip()
    return s or None


def _system_assembly_map(mbom: Dict[str, Any]) -> Tuple[Dict[str, Set[str]], Set[str]]:
    """Build {assembly_code: set(item_code)} and global set of all system item codes."""
    m: Dict[str, Set[str]] = {}
    all_items: Set[str] = set()
    for asm in mbom.get("assemblies") or []:
        code = asm.get("code")
        if not code:
            continue
        key = str(code).strip()
        items: Set[str] = set()
        for c in asm.get("components") or []:
            ic = _codes_from_component_row(c)
            if ic:
                items.add(ic)
                all_items.add(ic)
        m[key] = items
    for u in mbom.get("unclassified") or []:
        ic = _codes_from_component_row(u)
        if ic:
            all_items.add(ic)
    return m, all_items


def _manual_assembly_map(manual: Dict[str, Any]) -> Tuple[Dict[str, Set[str]], Set[str]]:
    """Parse manual JSON: assemblies[].code + components[] as strings or dicts with item_code."""
    m: Dict[str, Set[str]] = {}
    all_items: Set[str] = set()
    for asm in manual.get("assemblies") or []:
        code = asm.get("code")
        if not code:
            continue
        key = str(code).strip()
        items: Set[str] = set()
        for c in asm.get("components") or []:
            ic = _codes_from_component_row(c)
            if ic:
                items.add(ic)
                all_items.add(ic)
        m[key] = items
    return m, all_items


def _inverse_item_to_assembly(assembly_map: Dict[str, Set[str]]) -> Dict[str, str]:
    """One assembly per item_code (last assembly wins if duplicates — should not occur)."""
    inv: Dict[str, str] = {}
    for asm, items in assembly_map.items():
        for ic in items:
            inv[ic] = asm
    return inv


def _fix_unclassified_only_inverse(system_map: Dict[str, Set[str]], system_mbom: Dict[str, Any]) -> Dict[str, Optional[str]]:
    inv = _inverse_item_to_assembly(system_map)
    in_assembly = set(inv.keys())
    for u in system_mbom.get("unclassified") or []:
        ic = _codes_from_component_row(u)
        if ic and ic not in in_assembly:
            inv[ic] = None
    return inv


def _confidence_map(classification_details: Optional[List[Dict[str, Any]]]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    if not classification_details:
        return out
    for row in classification_details:
        ic = row.get("item_code")
        if not ic:
            continue
        c = row.get("confidence")
        try:
            out[str(ic).strip()] = int(c) if c is not None else 100
        except (TypeError, ValueError):
            out[str(ic).strip()] = 100
    return out


def _transformation_counts(classification_details: Optional[List[Dict[str, Any]]]) -> Tuple[int, int]:
    if not classification_details:
        return 0, 0
    cons = sum(1 for d in classification_details if d.get("is_consumable"))
    ph = sum(1 for d in classification_details if d.get("is_phantom"))
    return cons, ph


def evaluate_mbom(
    system_mbom: Dict[str, Any],
    manual_mbom: Dict[str, Any],
    *,
    classification_details: Optional[List[Dict[str, Any]]] = None,
    normalization_report: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Compare system MBOM dict (MBOMTree.to_dict()) to manual ground truth.

    Manual format::
        {
          "product": "...",
          "assemblies": [{"code": "SA-001", "components": ["RM-001", ...]}]
        }

    Optional ``classification_details`` (from ConversionResult) enables
    ``confidence_weighted_accuracy`` and transformation counts.

    Legacy keys (structure_match, component_match, missing, extra) are unchanged in meaning.

    Optional normalization_report (from ConversionResult) feeds errors.normalization_error.
    system_reliability_score blends true_accuracy, confidence_weighted_accuracy, and misplacement penalty.
    """
    system_map, system_all = _system_assembly_map(system_mbom)
    manual_map, manual_all = _manual_assembly_map(manual_mbom)

    manual_codes = set(manual_map.keys())
    system_codes = set(system_map.keys())
    matched_codes = manual_codes & system_codes

    if manual_codes:
        structure_match = int(round(100.0 * len(matched_codes) / len(manual_codes)))
    else:
        structure_match = 100

    den_legacy = sum(len(manual_map[c]) for c in matched_codes)
    if den_legacy > 0:
        num_legacy = sum(len(manual_map[c] & system_map[c]) for c in matched_codes)
        component_match = int(round(100.0 * num_legacy / den_legacy))
    elif matched_codes:
        component_match = 100
    else:
        component_match = 0

    missing: List[str] = sorted(manual_all - system_all)
    extra: List[str] = sorted(system_all - manual_all)

    # --- True accuracy: correct placement / total manual line items (all manual assemblies)
    total_manual_lines = sum(len(manual_map[c]) for c in manual_map)
    if total_manual_lines > 0:
        correct_placed = sum(
            len(manual_map[c] & system_map.get(c, set())) for c in manual_map
        )
        true_accuracy = int(round(100.0 * correct_placed / total_manual_lines))
    else:
        true_accuracy = 100

    # --- Misplacement: in both BOMs, different assembly (manual vs system)
    system_inv = _fix_unclassified_only_inverse(system_map, system_mbom)
    manual_inv = _inverse_item_to_assembly(manual_map)
    misplaced: List[Dict[str, str]] = []
    for ic in sorted(manual_all & system_all):
        sa = system_inv.get(ic)
        ma = manual_inv.get(ic)
        if sa != ma:
            misplaced.append(
                {
                    "item_code": ic,
                    "system": sa if sa is not None else "__unclassified__",
                    "manual": ma,
                }
            )
    misplacement_count = len(misplaced)

    # --- Confidence-weighted accuracy
    conf_map = _confidence_map(classification_details)
    consumables_detected, phantoms_detected = _transformation_counts(classification_details)

    if total_manual_lines > 0 and classification_details is not None:
        score = 0.0
        total_possible = 0.0
        for asm, items in manual_map.items():
            for ic in items:
                conf = float(conf_map.get(ic, 100))
                total_possible += conf
                sys_asm = system_inv.get(ic)
                if ic not in system_all:
                    score += 0.2 * conf
                elif sys_asm != asm:
                    score += 0.2 * conf
                else:
                    score += conf
        confidence_weighted_accuracy = int(round(100.0 * score / total_possible)) if total_possible > 0 else 100
    elif total_manual_lines > 0:
        # No details: align with scalar true accuracy (neutral confidence)
        confidence_weighted_accuracy = true_accuracy
    else:
        confidence_weighted_accuracy = 100

    norm_err = len((normalization_report or {}).get("conflicts") or [])
    misclass_ct = len(missing) + len(extra)
    misplacement_penalty = min(100.0, float(misplacement_count) * 25.0)
    srs = (
        float(true_accuracy) * 0.5
        + float(confidence_weighted_accuracy) * 0.3
        - misplacement_penalty * 0.2
    )
    system_reliability_score = int(round(max(0.0, min(100.0, srs))))
    errors_breakdown: Dict[str, int] = {
        "misclassification": misclass_ct,
        "misplacement": misplacement_count,
        "normalization_error": norm_err,
    }

    return {
        "structure_match": structure_match,
        "component_match": component_match,
        "true_accuracy": true_accuracy,
        "confidence_weighted_accuracy": confidence_weighted_accuracy,
        "missing": missing,
        "extra": extra,
        "misplaced": misplaced,
        "misplacement_count": misplacement_count,
        "consumables_detected": consumables_detected,
        "phantoms_detected": phantoms_detected,
        "errors": errors_breakdown,
        "system_reliability_score": system_reliability_score,
    }
