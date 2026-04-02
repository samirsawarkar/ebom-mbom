"""
ebom_to_mbom/normalization.py
Phase 6 — entity resolution: unit canonicalization, description similarity, merge / conflict report.
Runs after parse, before classification.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from typing import Any, Dict, List, Optional, Set, Tuple

from .models import EBOMItem

# Semantic merge: same spec fingerprint + normalized description similarity ≥ this.
_SEMANTIC_MERGE_MIN_SIM = 0.90

_QTY_DUPLICATE_TOLERANCE = 0.02


def normalize_description(raw: str) -> str:
    """
    Lowercase, strip punctuation to spaces, expand MS/SS and common unit tokens
    for deterministic similarity / dedupe (no ML).
    """
    if not raw:
        return ""
    s = raw.strip().lower()
    s = re.sub(r"\bms\b", " mild steel ", s)
    s = re.sub(r"\bss\b", " stainless steel ", s)
    s = re.sub(r"(?<![a-z0-9])mm(?![a-z0-9])", " millimeter ", s)
    s = re.sub(r"(?<![a-z0-9])kg(?![a-z0-9])", " kilogram ", s)
    s = re.sub(r"(?<![a-z0-9])ml(?![a-z0-9])", " milliliter ", s)
    s = re.sub(r"(?<![a-z0-9])g\b", " gram ", s)
    s = re.sub(r"(?<![a-z0-9])m\b(?![a-z0-9])", " meter ", s)
    s = re.sub(r"(?<![a-z0-9])l\b", " liter ", s)
    s = re.sub(r"[^\w\s]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _norm_parent(p: Optional[str]) -> str:
    if p is None:
        return "FINAL"
    s = str(p).strip()
    if not s or s.upper() == "FINAL":
        return "FINAL"
    return s


def _snapshot(it: EBOMItem) -> Dict[str, Any]:
    return {
        "item_code": it.item_code,
        "description": it.description,
        "qty": it.qty,
        "unit": it.unit,
        "category": it.category,
        "parent": it.parent,
    }


def _tokenize(desc: str) -> Set[str]:
    return set(re.findall(r"[a-z0-9]+", (desc or "").lower()))


def _has_any(tokens: Set[str], words: Set[str]) -> bool:
    return bool(tokens & words)


# Domain hints for synonym / family boosts (keep small; grease/oil penalized separately)
_STEEL = {"steel", "mild", "ms", "sheet", "metal"}
_COPPER_WIRE = {"copper", "wire", "wiring"}
_BREAKER = {"mcb", "breaker", "circuit"}
_PLC = {"plc", "programmable", "logic", "controller", "compact"}
_CONTACTOR = {"contactor", "phase", "3p", "63a"}
_PAINT = {"paint", "primer", "white"}
_TIE = {"cable", "tie", "zip", "pack"}
_LABEL = {"label", "sticker"}
_GREASE = {"grease", "lubrication", "lube"}
_OIL = {"oil"}


def description_similarity(a: str, b: str) -> float:
    """Token Jaccard + small domain bonuses on normalize_description output."""
    na, nb = normalize_description(a or ""), normalize_description(b or "")
    ta, tb = _tokenize(na), _tokenize(nb)
    if not ta and not tb:
        return 1.0
    union = ta | tb
    inter = ta & tb
    jacc = len(inter) / len(union) if union else 1.0
    bonus = 0.0

    if _has_any(ta, _BREAKER) and _has_any(tb, _BREAKER):
        bonus += 0.38
    if (_has_any(ta, {"mcb"}) and _has_any(tb, {"breaker", "circuit"})) or (
        _has_any(tb, {"mcb"}) and _has_any(ta, {"breaker", "circuit"})
    ):
        bonus += 0.32

    if _has_any(ta, _STEEL) and _has_any(tb, _STEEL):
        bonus += 0.62
    if _has_any(ta, _COPPER_WIRE) and _has_any(tb, _COPPER_WIRE):
        bonus += 0.58
    if _has_any(ta, {"copper"}) and _has_any(tb, {"copper"}):
        if (_has_any(ta, {"wire"}) and _has_any(tb, {"wiring"})) or (
            _has_any(tb, {"wire"}) and _has_any(ta, {"wiring"})
        ):
            bonus += 0.06
    if _has_any(ta, _PLC) and _has_any(tb, _PLC):
        bonus += 0.58
        al, bl = (a or "").lower(), (b or "").lower()
        # 2+ digit runs (matches "16" inside "16IO" and "(16 I/O)")
        nums_a = set(re.findall(r"\d{2,}", al))
        nums_b = set(re.findall(r"\d{2,}", bl))
        if nums_a & nums_b:
            bonus += 0.32
    if _has_any(ta, _CONTACTOR) and _has_any(tb, _CONTACTOR):
        bonus += 0.46
    if _has_any(ta, _PAINT) and _has_any(tb, _PAINT):
        bonus += 0.3
    if _has_any(ta, _TIE) and _has_any(tb, _TIE):
        bonus += 0.35
        if ("cable" in ta and "zip" in tb) or ("zip" in ta and "cable" in tb):
            bonus += 0.28
    if _has_any(ta, _LABEL) and _has_any(tb, _LABEL):
        bonus += 0.28

    # Do not merge grease with oil as the same fluid
    if (_has_any(ta, _GREASE) and _has_any(tb, _OIL)) or (_has_any(tb, _GREASE) and _has_any(ta, _OIL)):
        bonus -= 0.55

    return max(0.0, min(1.0, jacc + bonus))


def _unit_base(u: str) -> str:
    return re.sub(r"\s+", "", (u or "").strip().lower())


def to_canonical(qty: float, unit: str) -> Tuple[float, str, str]:
    """
    Return (canonical_qty, canonical_unit, dimension).
    dimension: count | length_m | volume_L | mass_kg | unknown
    """
    u = _unit_base(unit)
    count_aliases = {
        "unit",
        "units",
        "pcs",
        "pc",
        "piece",
        "pieces",
        "ea",
        "each",
        "no",
        "nos",
        "",
    }
    if u in count_aliases:
        return qty, "pcs", "count"
    if u == "mm":
        return qty / 1000.0, "m", "length_m"
    if u == "cm":
        return qty / 100.0, "m", "length_m"
    if u == "km":
        return qty * 1000.0, "m", "length_m"
    if u == "m":
        return qty, "m", "length_m"
    if u == "ml":
        return qty / 1000.0, "L", "volume_L"
    if u in ("l", "lt", "ltr", "litre", "litres", "liter", "liters"):
        return qty, "L", "volume_L"
    if u in ("g", "gm"):
        return qty / 1000.0, "kg", "mass_kg"
    if u == "kg":
        return qty, "kg", "mass_kg"
    if u in ("t", "mt", "ton", "tonne", "tonnes", "tons", "metricton"):
        return qty * 1000.0, "kg", "mass_kg"
    return qty, unit.strip() or "pcs", "unknown"


def _dimensions_compatible(dim_a: str, dim_b: str) -> bool:
    if dim_a == "unknown" or dim_b == "unknown":
        return dim_a == dim_b
    return dim_a == dim_b


def _merge_categories(c1: str, c2: str) -> Tuple[Optional[str], bool]:
    """Returns (merged_category, conflict)."""
    a, b = (c1 or "").strip(), (c2 or "").strip()
    if a and b and a != b:
        return None, True
    return (a or b or ""), False


def _pick_description(d1: str, d2: str) -> str:
    if len(d1) >= len(d2):
        return d1
    return d2


def _units_equivalent_for_dedupe(ua_raw: str, ub_raw: str) -> bool:
    """Same spelling or both count-style aliases → duplicate-row detection may apply."""
    a, b = _unit_base(ua_raw), _unit_base(ub_raw)
    if a == b:
        return True
    countish = {"unit", "units", "pcs", "pc", "ea", "each", "no", "nos", ""}
    return a in countish and b in countish


def _qty_merge_decision(qa: float, qb: float) -> Tuple[Optional[float], str]:
    """Only ≤2% spread → keep max (deduplicated). Any larger difference → conflict (no silent merge)."""
    mx, mn = max(qa, qb), min(qa, qb)
    denom = max(abs(mx), 1e-12)
    spread = (mx - mn) / denom
    if spread <= _QTY_DUPLICATE_TOLERANCE:
        return mx, "deduplicated"
    return None, "qty_conflict"


def _combine_merge_type(prev: Optional[str], step: str) -> str:
    if prev == "summed" or step == "summed":
        return "summed"
    return "deduplicated"


def _cable_wire_product_mismatch(d1: str, d2: str) -> bool:
    """Block merging cable-shaped vs wire-shaped lines when similarity is high (spec > similarity)."""
    t1 = _tokenize(normalize_description(d1))
    t2 = _tokenize(normalize_description(d2))

    def shape(t: Set[str]) -> Tuple[bool, bool]:
        return ("cable" in t, "wire" in t or "wiring" in t)

    return shape(t1) != shape(t2)


def _merge_preclean_fields(a: EBOMItem, b: EBOMItem) -> Tuple[Optional[Tuple[str, ...]], Optional[str]]:
    tags_a, tags_b = getattr(a, "preclean_extra_tags", None), getattr(b, "preclean_extra_tags", None)
    tags = tags_a or tags_b
    flag = None
    if getattr(a, "preclean_flag", None) == "UNSAFE" or getattr(b, "preclean_flag", None) == "UNSAFE":
        flag = "UNSAFE"
    return tags, flag


def _merge_original_type_tags_field(a: EBOMItem, b: EBOMItem) -> Tuple[str, ...]:
    oa = set(getattr(a, "original_type_tags", None) or ())
    ob = set(getattr(b, "original_type_tags", None) or ())
    if not oa:
        return tuple(sorted(ob))
    if not ob:
        return tuple(sorted(oa))
    return tuple(sorted(oa & ob))


def _try_merge_pair(
    a: EBOMItem, b: EBOMItem
) -> Tuple[Optional[EBOMItem], Optional[str], float, str]:
    """
    On success: (merged, None, confidence, merge_step_type).
    On failure: (None, reason, sim_or_0, '').
    """
    if _norm_parent(a.parent) != _norm_parent(b.parent):
        return None, "parent_mismatch", 0.0, ""

    cat, cat_conflict = _merge_categories(a.category, b.category)
    if cat_conflict:
        return None, "category_mismatch", 0.0, ""

    qa, ua, da = to_canonical(a.qty, a.unit)
    qb, ub, db = to_canonical(b.qty, b.unit)
    if not _dimensions_compatible(da, db):
        return None, "incompatible_units", 0.0, ""

    from .conflict_resolution import _fingerprint, extract_spec_signature

    mta = getattr(a, "preclean_extra_tags", None)
    mtb = getattr(b, "preclean_extra_tags", None)
    sa = extract_spec_signature(a.description or "", merge_tags=mta)
    sb = extract_spec_signature(b.description or "", merge_tags=mtb)
    if _fingerprint(sa) != _fingerprint(sb):
        return None, "spec_mismatch", 0.0, ""
    tta = tuple(sorted(sa.get("type_tags") or []))
    ttb = tuple(sorted(sb.get("type_tags") or []))
    if tta != ttb:
        return None, "type_tags_mismatch", 0.0, ""
    if _cable_wire_product_mismatch(a.description or "", b.description or ""):
        return None, "cable_wire_distinction", 0.0, ""

    sim = description_similarity(a.description, b.description)
    # Treat float noise at the threshold as meeting the bar (e.g. 0.899999…).
    if sim + 1e-9 < _SEMANTIC_MERGE_MIN_SIM:
        return None, "similarity_below_threshold", sim, ""

    qty_out, merge_step = _qty_merge_decision(qa, qb)
    if qty_out is None:
        return None, "qty_spread_exceeds_tolerance", sim, ""

    desc = _pick_description(a.description, b.description)
    parent_out = a.parent if a.parent else b.parent
    if _norm_parent(a.parent) == "FINAL":
        parent_out = None

    if getattr(a, "merge_source_items", None):
        sources = list(a.merge_source_items) + [_snapshot(b)]
    else:
        sources = [_snapshot(a), _snapshot(b)]
    ptags, pflag = _merge_preclean_fields(a, b)
    otags = _merge_original_type_tags_field(a, b)
    merged = EBOMItem(
        item_code=a.item_code.strip(),
        description=desc,
        qty=qty_out,
        unit=ua,
        category=cat or "",
        parent=parent_out,
        merge_source_items=sources,
        resolution_confidence=round(sim, 4),
        merge_type=merge_step,
        preclean_extra_tags=ptags,
        preclean_flag=pflag,
        original_type_tags=otags,
    )
    return merged, None, sim, merge_step


def _conflict_severity(reason: str, candidates: List[Dict[str, Any]]) -> str:
    if reason == "parent_mismatch":
        return "HIGH"
    if reason in (
        "spec_mismatch",
        "type_tags_mismatch",
        "cable_wire_distinction",
        "qty_spread_exceeds_tolerance",
    ):
        return "MEDIUM"
    if reason in ("incompatible_units", "category_mismatch"):
        return "MEDIUM"
    if reason == "similarity_below_threshold":
        blob = " ".join(str(c.get("description", "")).lower() for c in candidates)
        if (("grease" in blob) or ("lubrication" in blob) or ("lube" in blob)) and ("oil" in blob):
            return "HIGH"
        return "LOW"
    return "LOW"


def _reason_label(reason: str) -> str:
    return {
        "parent_mismatch": "parent mismatch",
        "incompatible_units": "unit mismatch",
        "category_mismatch": "category mismatch",
        "similarity_below_threshold": "semantic mismatch",
        "spec_mismatch": "spec mismatch",
        "type_tags_mismatch": "type tags mismatch",
        "cable_wire_distinction": "cable vs wire distinction",
        "qty_spread_exceeds_tolerance": "quantity spread exceeds merge band",
    }.get(reason, reason or "unknown")


def _reduce_group(code: str, group: List[EBOMItem]) -> Tuple[List[EBOMItem], Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """
    Returns (output_rows, merged_report_entry or None, conflict_dict or None).
    """
    if len(group) == 1:
        it = group[0]
        q, u, _ = to_canonical(it.qty, it.unit)
        if q != it.qty or u != it.unit:
            it = replace(it, qty=q, unit=u)
        return [it], None, None

    acc = group[0]
    min_conf = 1.0
    combined_mt: Optional[str] = None
    for nxt in group[1:]:
        merged, reason, sim, step_mt = _try_merge_pair(acc, nxt)
        if merged is None:
            cand = [_snapshot(x) for x in group]
            conflict = {
                "item_code": code,
                "issue": "possible_duplicate",
                "reason": reason,
                "candidates": cand,
                "severity": _conflict_severity(reason or "", cand),
                "reason_label": _reason_label(reason or ""),
            }
            return group, None, conflict
        min_conf = min(min_conf, sim)
        combined_mt = _combine_merge_type(combined_mt, step_mt)
        acc = merged
        acc.resolution_confidence = round(min_conf, 4)
        acc.merge_type = combined_mt

    merged_entry: Dict[str, Any] = {
        "item_code": code,
        "resolution_confidence": acc.resolution_confidence,
        "source_count": len(group),
        "canonical_unit": acc.unit,
        "normalized_qty": acc.qty,
        "merge_type": combined_mt or "deduplicated",
        "sources": [s["description"] for s in (acc.merge_source_items or [])],
        "merge_source_items": acc.merge_source_items,
    }
    return [acc], merged_entry, None


def normalize_items(items: List[EBOMItem]) -> Tuple[List[EBOMItem], Dict[str, Any]]:
    """
    Group by item_code, merge duplicates when similarity and units allow; else emit conflicts.

    Returns (normalized_item_list, normalization_report) with keys merged_items, conflicts.
    """
    by_code: Dict[str, List[EBOMItem]] = defaultdict(list)
    for it in items:
        by_code[it.item_code.strip()].append(it)

    out: List[EBOMItem] = []
    merged_items: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []

    for code in sorted(by_code.keys()):
        group = by_code[code]
        rows, merged_entry, conflict = _reduce_group(code, group)
        out.extend(rows)
        if merged_entry:
            merged_items.append(merged_entry)
        if conflict:
            conflicts.append(conflict)

    report: Dict[str, Any] = {
        "merged_items": merged_items,
        "conflicts": conflicts,
    }
    return out, report
