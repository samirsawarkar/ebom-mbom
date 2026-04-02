"""
Production Safety Layer — deterministic checks after resolution, before ERP validation.
Does not modify normalization or conflict_resolution merge logic; filters/quarantines classified rows.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import replace
from typing import Any, Dict, List, Optional, Set, Tuple

from .conflict_resolution import extract_spec_signature
from .models import ClassifiedItem, EBOMItem
from .normalization import _unit_base, to_canonical

_NON_MATERIAL_RE = re.compile(r"^(INT|REF|TMP|DUMMY)[-_]?\d*$", re.IGNORECASE)

# v2.2 — HIGH quarantine rows that must not trip block_erp (derived / informational only).
_NON_ERP_BLOCKING_REASONS = frozenset({"parent_unresolved", "orphan_parent"})


def quarantine_entry_blocks_erp(entry: Dict[str, Any]) -> bool:
    """True if this quarantine row should contribute to ERP hard-stop (HIGH + not on derived allowlist)."""
    if str(entry.get("severity", "")) != "HIGH":
        return False
    r = str(entry.get("reason", ""))
    if r in _NON_ERP_BLOCKING_REASONS:
        return False
    return True


# v2.3 — priority when multiple blockers hit the same item_code (lower number wins).
_V23_BLOCK_PRIORITY: Dict[str, int] = {
    "invalid_quantity": 0,
    "spec_conflict": 1,
    "unit_domain_mismatch": 2,
    "invalid_parent": 3,
    "quantity_drift": 4,
}
_V23_DEFAULT_PRIORITY = 100


def _v23_reason_priority(reason: str) -> int:
    return _V23_BLOCK_PRIORITY.get(reason, _V23_DEFAULT_PRIORITY)


# v2.3 — same family as original type_tags ⇒ no type_tag_drift (deterministic tag → family).
TYPE_FAMILY_MAP: Dict[str, str] = {
    "bolt": "mechanical_fastener",
    "nut": "mechanical_fastener",
    "washer": "mechanical_fastener",
    "structural": "mechanical_structure",
    "oil": "fluid_lubricant",
    "grease": "fluid_lubricant",
    "lubricant": "fluid_lubricant",
    "coolant": "fluid_lubricant",
    "wire": "electrical_wire",
    "breaker": "electrical_protection",
    "contactor": "electrical_switching",
    "plc": "electrical_control",
    "paint": "coating",
    "pump": "mechanical_fluid",
}


def _type_tag_families(tags: Set[str]) -> Set[str]:
    return {TYPE_FAMILY_MAP[t] for t in tags if t in TYPE_FAMILY_MAP}


def _resolution_blocking_records(resolution_report: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Structured HIGH blockers from conflict resolution + pre-resolution quantity safety."""
    rr = resolution_report or {}
    out: List[Dict[str, Any]] = []
    if rr.get("block_erp"):
        out.append({"item_code": "_pipeline", "reason": "resolution_failure", "severity": "HIGH"})
    for q in rr.get("quarantined") or []:
        if q.get("severity") == "HIGH":
            out.append(
                {
                    "item_code": str(q.get("item_code", "")).strip(),
                    "reason": "resolution_quarantine",
                    "severity": "HIGH",
                }
            )
    qs = rr.get("quantity_safety") or {}
    if qs.get("block_erp"):
        for q in qs.get("quarantined") or []:
            out.append(
                {
                    "item_code": str(q.get("item_code", "")).strip(),
                    "reason": "invalid_quantity",
                    "severity": "HIGH",
                }
            )
    return out


def compute_minimal_blocking_blockers(
    quarantined: List[Dict[str, Any]],
    resolution_report: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    v2.3 — dedupe by (item_code, reason), then one root reason per item_code via priority collapse.
    Output: {item_code, reason, impacted_rows_count, severity: HIGH}.
    """
    raw: List[Dict[str, Any]] = []
    for q in quarantined:
        if not quarantine_entry_blocks_erp(q):
            continue
        raw.append(
            {
                "item_code": str(q.get("item_code", "")).strip(),
                "reason": str(q.get("reason", "")),
                "severity": str(q.get("severity", "HIGH")),
            }
        )
    raw.extend(_resolution_blocking_records(resolution_report))

    pair_counts: Dict[Tuple[str, str], int] = defaultdict(int)
    for r in raw:
        pair_counts[(r["item_code"], r["reason"])] += 1

    grouped: List[Dict[str, Any]] = []
    for (code, reason), cnt in sorted(pair_counts.items()):
        grouped.append(
            {
                "item_code": code,
                "reason": reason,
                "impacted_rows_count": cnt,
                "severity": "HIGH",
            }
        )

    by_code: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for g in grouped:
        by_code[g["item_code"]].append(g)

    minimal: List[Dict[str, Any]] = []
    for code in sorted(by_code.keys()):
        items = by_code[code]
        best_p = min(_v23_reason_priority(x["reason"]) for x in items)
        winners = [x for x in items if _v23_reason_priority(x["reason"]) == best_p]
        winners.sort(key=lambda x: x["reason"])
        minimal.append(
            {
                "item_code": code,
                "reason": winners[0]["reason"],
                "impacted_rows_count": sum(x["impacted_rows_count"] for x in winners),
                "severity": "HIGH",
            }
        )
    return minimal


# v2.4 — deterministic engineer-facing copy (no ML / no guessed part numbers).
_V24_DEFAULT_ACTIONS: Dict[str, str] = {
    "resolution_failure": "Review conflict_resolution HIGH groups and quarantined rows in the resolution report",
    "resolution_quarantine": "Resolve the ambiguous merge group for this item_code in conflict_resolution",
    "hierarchy_conflict": "Remove circular parent chain or self-parent reference",
    "type_tag_drift": "Align description or preclean tags with original_type_tags snapshot",
    "unclassified_material": "Set category or extend data/rules.json keywords for this line",
    "unresolved_namespace": "Resolve __NS namespace or move row under a valid parent assembly",
    "duplicate_under_parent": "Use one spec per (parent, item_code) or assign distinct item_codes",
    "semantic_merge_conflict": "Split lines or align type_tags / domain tokens so merge rules can apply",
    "qty_conflict": "Bring quantities within 2% spread or split into separate item_codes",
    "quantity_anomaly": "Reconcile outlier quantities under the same item_code",
    "post_resolution_failure": "Remove duplicate (parent, item_code) or unify units for this code",
    "merged_duplicate": "Review merged row (informational)",
}

_V24_WHAT_WRONG: Dict[str, str] = {
    "invalid_quantity": "Quantity violates rules (non-positive or blocked code)",
    "spec_conflict": "Multiple incompatible specs share the same resolved item_code",
    "unit_domain_mismatch": "Unit does not match the inferred type domain (count / length / volume)",
    "invalid_parent": "Referenced parent assembly is missing from the BOM",
    "quantity_drift": "Output quantity differs from input by more than the allowed tolerance",
    "resolution_failure": "Conflict resolution blocked the pipeline",
    "resolution_quarantine": "Unresolved ambiguity in conflict resolution",
    "hierarchy_conflict": "Invalid parent hierarchy (cycle or repeated link)",
    "type_tag_drift": "Extracted type_tags no longer overlap the original snapshot",
    "unclassified_material": "Line is not classifiable under current rules",
    "unresolved_namespace": "Unresolved __NS placeholder under a non-final parent",
    "duplicate_under_parent": "Duplicate row under same parent with different spec",
    "semantic_merge_conflict": "Semantic merge preconditions failed (tags, domain, or markers)",
    "qty_conflict": "Quantities under the same parent and code exceed merge spread",
    "quantity_anomaly": "Quantity outlier vs siblings for this item_code",
    "post_resolution_failure": "Duplicate key or mixed units after resolution",
}

_V24_WHY_MATTERS: Dict[str, str] = {
    "invalid_quantity": "ERP and MBOM export require valid, positive quantities per policy.",
    "spec_conflict": "ERP cannot store one part number with conflicting technical definitions.",
    "unit_domain_mismatch": "Downstream calculations assume units match the part type.",
    "invalid_parent": "Structure is inconsistent; children cannot be placed in the tree.",
    "quantity_drift": "Totals no longer match the source BOM within tolerance.",
    "resolution_failure": "Merged BOM did not satisfy resolution safety gates.",
    "resolution_quarantine": "Ambiguous rows were withheld from automatic merge.",
    "hierarchy_conflict": "Cyclic BOMs cannot be exploded or published.",
    "type_tag_drift": "Silent reclassification could mis-route the part.",
    "unclassified_material": "Unclassified lines cannot be assigned to a manufacturing assembly.",
    "unresolved_namespace": "Placeholder codes must be resolved before release.",
    "duplicate_under_parent": "Duplicates with different specs must not collapse to one line.",
    "semantic_merge_conflict": "Merge rules refuse to combine incompatible semantics.",
    "qty_conflict": "Wide quantity spread exceeds the automatic merge threshold.",
    "quantity_anomaly": "Extreme quantity vs peers indicates a data error.",
    "post_resolution_failure": "Structure or units are inconsistent after the last merge pass.",
}


def _dependent_rows_invalid_parent(parent_code: str, quarantined: List[Dict[str, Any]]) -> int:
    p = (parent_code or "").strip()
    return sum(
        1
        for q in quarantined
        if q.get("reason") == "parent_unresolved" and str(q.get("parent", "")).strip() == p
    )


def _quantity_safety_has_item(
    item_code: str,
    resolution_report: Optional[Dict[str, Any]],
) -> bool:
    ic = (item_code or "").strip()
    qs = (resolution_report or {}).get("quantity_safety") or {}
    for q in qs.get("quarantined") or []:
        if str(q.get("item_code", "")).strip() == ic:
            return True
    return False


def _effort_score_v25(
    reason: str,
    item_code: str,
    resolution_report: Optional[Dict[str, Any]],
) -> int:
    """
    v2.5 — deterministic effort 1 (easiest) … 5 (hardest). Behavioral ordering only.
    invalid_quantity: quantity_safety quarantine ⇒ non-positive / blocked-row path ⇒ 1; else 2.
    """
    if reason == "invalid_quantity":
        if _quantity_safety_has_item(item_code, resolution_report):
            return 1
        return 2
    if reason in ("invalid_parent", "unit_domain_mismatch"):
        return 2
    if reason == "spec_conflict":
        return 4
    if reason in ("quantity_drift", "type_tag_drift"):
        return 3
    if reason == "resolution_failure":
        return 5
    return 3


def _recommended_action_v24(
    reason: str,
    item_code: str,
    quarantined: List[Dict[str, Any]],
    resolution_report: Optional[Dict[str, Any]],
) -> str:
    if reason == "invalid_quantity":
        if _quantity_safety_has_item(item_code, resolution_report):
            return "Remove or correct invalid quantity row"
        return "Normalize quantities and merge"
    if reason == "spec_conflict":
        return "Split into separate item_codes based on spec"
    if reason == "unit_domain_mismatch":
        return "Convert to consistent unit or split by unit"
    if reason == "invalid_parent":
        n = _dependent_rows_invalid_parent(item_code, quarantined)
        if n:
            return f"Fix parent; affects {n} dependent row(s)"
        return "Assign correct parent (check most frequent or logical parent)"
    if reason == "quantity_drift":
        return "Recalculate and align quantities within tolerance"
    return _V24_DEFAULT_ACTIONS.get(
        reason,
        "Review the production_safety quarantine entry and correct the source BOM",
    )


def _suggested_fix_preview_v24(
    reason: str,
    item_code: str,
    quarantined: List[Dict[str, Any]],
) -> Optional[str]:
    c = (item_code or "").strip()
    if reason == "spec_conflict":
        return f"{c}: Assign distinct item_codes per spec (use __ suffixes, one fingerprint per code)"
    if reason == "unit_domain_mismatch":
        return f"{c}: Pick one canonical unit for this type (pcs vs m vs L) across all rows"
    if reason == "invalid_parent":
        n = _dependent_rows_invalid_parent(c, quarantined)
        if n:
            return f"{c}: Add this assembly to the BOM or retarget the {n} child row(s) to an existing parent"
        return f"{c}: Add this assembly to the BOM or correct parent references"
    if reason == "quantity_drift":
        return f"{c}: Adjust quantities so post-merge totals stay within 2% of input for this root"
    if reason == "duplicate_under_parent":
        return f"{c}: Split by parent or by spec so each (parent, item_code) has one spec"
    if reason == "qty_conflict":
        return f"{c}: Narrow qty spread to ≤2% or use separate item_codes per qty line"
    if reason == "post_resolution_failure":
        return f"{c}: Deduplicate rows or split so each item_code uses one unit"
    if reason == "resolution_quarantine":
        return f"{c}: Pick one winning row or split the group in the resolution UI/report"
    if reason == "resolution_failure":
        return "Pipeline: resolve all HIGH quarantine rows in the resolution report, then re-run"
    return None


def _enrich_minimal_blocker_v24(
    blocker: Dict[str, Any],
    quarantined: List[Dict[str, Any]],
    resolution_report: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    reason = str(blocker.get("reason", ""))
    code = str(blocker.get("item_code", "")).strip()
    out = dict(blocker)
    if reason == "invalid_parent":
        n = _dependent_rows_invalid_parent(code, quarantined)
        if n:
            out["impacted_rows_count"] = n
    sev = str(blocker.get("severity", "HIGH"))
    out["severity"] = sev
    rec = _recommended_action_v24(reason, code, quarantined, resolution_report)
    out["recommended_action"] = rec
    preview = _suggested_fix_preview_v24(reason, code, quarantined)
    if preview is not None:
        out["suggested_fix_preview"] = preview
    out["what_is_wrong"] = _V24_WHAT_WRONG.get(
        reason,
        f"Blocking reason: {reason}",
    )
    out["why_it_matters"] = _V24_WHY_MATTERS.get(
        reason,
        "Blocks ERP / MBOM export until this row is corrected.",
    )
    out["what_to_do"] = rec
    return out


def finalize_blocking_reasons_v24(
    minimal: List[Dict[str, Any]],
    quarantined: List[Dict[str, Any]],
    resolution_report: Optional[Dict[str, Any]],
) -> Tuple[
    List[Dict[str, Any]],
    List[Dict[str, Any]],
    Optional[Dict[str, Any]],
    List[Dict[str, Any]],
]:
    """
    v2.4 + v2.5 — actionable + effort-aware layer.
    blocking_reasons / fix_order: priority-sorted (unchanged policy).
    quick_fix_order: effort_score ascending, then priority, then item_code.
    """
    enriched = [
        _enrich_minimal_blocker_v24(b, quarantined, resolution_report) for b in minimal
    ]
    for row in enriched:
        r = str(row.get("reason", ""))
        code = str(row.get("item_code", "")).strip()
        es = _effort_score_v25(r, code, resolution_report)
        row["effort_score"] = es
        row["quick_win"] = es <= 2
        row["ui_hint"] = "Quick fix" if row["quick_win"] else "Requires attention"
    fix_order = sorted(
        enriched,
        key=lambda x: (_v23_reason_priority(str(x.get("reason", ""))), str(x.get("item_code", ""))),
    )
    quick_fix_order = sorted(
        enriched,
        key=lambda x: (
            int(x.get("effort_score", 3)),
            _v23_reason_priority(str(x.get("reason", ""))),
            str(x.get("item_code", "")),
        ),
    )
    fix_this_first: Optional[Dict[str, Any]] = fix_order[0] if fix_order else None
    return fix_order, fix_order, fix_this_first, quick_fix_order


def build_issue_groups(quarantined: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Collapse invalid_parent + dependent parent_unresolved rows for reporting."""
    groups: List[Dict[str, Any]] = []
    for r in quarantined:
        if r.get("reason") != "invalid_parent":
            continue
        pcode = str(r.get("item_code", ""))
        deps = [
            q
            for q in quarantined
            if q.get("reason") == "parent_unresolved" and str(q.get("parent", "")) == pcode
        ]
        root_issue = {
            "item_code": pcode,
            "reason": "invalid_parent",
            "severity": r.get("severity", "HIGH"),
            "detail": r.get("detail"),
            "synthetic": r.get("synthetic"),
        }
        groups.append(
            {
                "root_issue": root_issue,
                "impacted_rows_count": len(deps),
                "dependent_reason": "parent_unresolved",
            }
        )
    return groups


def build_ui_issue_layers(quarantined: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """Root vs derived copy for clients (invalid_parent collapse)."""
    root_blocking: List[Dict[str, Any]] = []
    derived_informational: List[Dict[str, Any]] = []
    for r in quarantined:
        if r.get("reason") != "invalid_parent":
            continue
        pcode = str(r.get("item_code", ""))
        n = sum(
            1
            for q in quarantined
            if q.get("reason") == "parent_unresolved" and str(q.get("parent", "")) == pcode
        )
        root_blocking.append(
            {
                "tier": "root",
                "blocks_erp": True,
                "emoji": "🔴",
                "summary": f"{pcode} — Invalid parent (not found in BOM)",
                "item_code": pcode,
                "reason": "invalid_parent",
            }
        )
        if n:
            derived_informational.append(
                {
                    "tier": "derived",
                    "blocks_erp": False,
                    "emoji": "🟡",
                    "summary": f"{n} component(s) affected",
                    "parent_code": pcode,
                    "impacted_rows_count": n,
                }
            )
    return {"root_blocking": root_blocking, "derived_informational": derived_informational}


def finalize_production_safety_report(
    safety_report: Dict[str, Any],
    resolution_report: Optional[Dict[str, Any]],
) -> None:
    """Recompute block_erp, blocking_reasons, and UI groupings from merged quarantine list."""
    qu = list(safety_report.get("quarantined") or [])
    resolution_block = bool((resolution_report or {}).get("block_erp"))
    qty_block = bool(((resolution_report or {}).get("quantity_safety") or {}).get("block_erp"))
    safety_blocks = any(quarantine_entry_blocks_erp(q) for q in qu)
    safety_report["block_erp"] = resolution_block or qty_block or safety_blocks
    _minimal = compute_minimal_blocking_blockers(qu, resolution_report)
    _br, _fo, _ff, _qfo = finalize_blocking_reasons_v24(_minimal, qu, resolution_report)
    safety_report["blocking_reasons"] = _br
    safety_report["fix_order"] = _fo
    safety_report["fix_this_first"] = _ff
    safety_report["quick_fix_order"] = _qfo
    safety_report["issue_groups"] = build_issue_groups(qu)
    safety_report["ui_issue_layers"] = build_ui_issue_layers(qu)
    safety_report["block_erp_safety_only"] = safety_blocks


CONFLICT_TOKENS: Dict[str, List[Tuple[str, str]]] = {
    "mechanical": [("bolt", "nut"), ("shaft", "bearing")],
    "electrical": [("ac", "dc"), ("input", "output")],
    "fluid": [("oil", "grease"), ("air", "water")],
    "coating": [("paint", "primer")],
}

TAG_TO_DOMAIN: Dict[str, str] = {
    "bolt": "mechanical",
    "nut": "mechanical",
    "washer": "mechanical",
    "oil": "fluid",
    "grease": "fluid",
    "lubricant": "fluid",
    "coolant": "fluid",
    "breaker": "electrical",
    "contactor": "electrical",
    "plc": "electrical",
    "wire": "electrical",
    "paint": "coating",
    "structural": "mechanical",
}

# First matching tag (sorted) that appears in this map drives unit-domain check.
UNIT_DOMAIN_TAGS: Tuple[str, ...] = ("bolt", "nut", "washer", "wire", "oil", "grease", "paint")

_SEMANTIC_MARKERS: frozenset = frozenset(
    {
        "paint",
        "primer",
        "oil",
        "grease",
        "bolt",
        "nut",
        "shaft",
        "bearing",
        "ac",
        "dc",
        "input",
        "output",
        "air",
        "water",
    }
)


def quantity_safety_check_items(items: List[EBOMItem]) -> Tuple[List[EBOMItem], Dict[str, Any]]:
    """
    Pre-resolution: quarantine only rows with qty <= 0. Valid rows for the same item_code continue.
    If all rows for an item_code are invalid, the entire code is blocked (nothing passes through).
    """
    by_code: Dict[str, List[EBOMItem]] = defaultdict(list)
    for it in items:
        c = (it.item_code or "").strip()
        if c:
            by_code[c].append(it)

    entirely_blocked: Set[str] = set()
    for code, group in by_code.items():
        if all(float(x.qty) <= 0 for x in group):
            entirely_blocked.add(code)

    out: List[EBOMItem] = []
    quarantined: List[Dict[str, Any]] = []
    for it in items:
        c = (it.item_code or "").strip()
        if not c:
            out.append(it)
            continue
        if float(it.qty) <= 0:
            quarantined.append(
                {
                    "item_code": c,
                    "description": it.description,
                    "reason": "invalid_quantity",
                    "severity": "HIGH",
                }
            )
            continue
        if c in entirely_blocked:
            quarantined.append(
                {
                    "item_code": c,
                    "description": it.description,
                    "reason": "invalid_quantity",
                    "severity": "HIGH",
                    "detail": "item_code_blocked_all_rows_invalid",
                }
            )
            continue
        out.append(it)

    removed_codes = sorted(entirely_blocked)
    block_erp = bool(quarantined)
    return out, {
        "quarantined": quarantined,
        "removed_codes": removed_codes,
        "entirely_blocked_codes": removed_codes,
        "block_erp": block_erp,
    }


def _parent_norm(p: Any) -> str:
    if p is None:
        return "FINAL"
    s = str(p).strip()
    if not s or s.upper() == "FINAL":
        return "FINAL"
    return s


def _is_non_material(item_code: str) -> bool:
    c = (item_code or "").strip()
    return bool(_NON_MATERIAL_RE.match(c))


def _merge_tags(item: Any) -> Optional[Tuple[str, ...]]:
    return getattr(item, "preclean_extra_tags", None)


def _spec_key_from_ci(ci: ClassifiedItem) -> str:
    sig = extract_spec_signature(ci.item.description or "", merge_tags=_merge_tags(ci.item))
    return json.dumps(sig, sort_keys=True, default=str)


def _type_tags_for_ci(ci: ClassifiedItem) -> Tuple[str, ...]:
    sig = extract_spec_signature(ci.item.description or "", merge_tags=_merge_tags(ci.item))
    return tuple(sorted(sig.get("type_tags") or []))


def _desc_tokens(d: str) -> Set[str]:
    return set(re.findall(r"[a-z0-9]+", (d or "").lower()))


def _domains_for_group(group: List[ClassifiedItem]) -> Set[str]:
    doms: Set[str] = set()
    for g in group:
        for t in extract_spec_signature(g.item.description, merge_tags=_merge_tags(g.item)).get("type_tags") or []:
            d = TAG_TO_DOMAIN.get(t)
            if d:
                doms.add(d)
    return doms


def _domain_pair_conflict(group: List[ClassifiedItem]) -> bool:
    toks = [_desc_tokens(g.item.description) for g in group]
    domains = _domains_for_group(group)
    for dom in domains:
        pairs = CONFLICT_TOKENS.get(dom) or []
        for a, b in pairs:
            for i in range(len(toks)):
                for j in range(len(toks)):
                    if i == j:
                        continue
                    if a in toks[i] and b in toks[j]:
                        return True
                    if b in toks[i] and a in toks[j]:
                        return True
    return False


def _type_tags_consistent(group: List[ClassifiedItem]) -> bool:
    if not group:
        return True
    t0 = _type_tags_for_ci(group[0])
    return all(_type_tags_for_ci(g) == t0 for g in group)


def _root_code(item_code: str) -> str:
    s = (item_code or "").strip()
    if "__" in s:
        return s.split("__", 1)[0]
    return s


def _semantic_marker_tuple(description: str) -> Tuple[str, ...]:
    t = _desc_tokens(description or "")
    found = sorted(_SEMANTIC_MARKERS & t)
    return tuple(found)


def _semantic_markers_differ(group: List[ClassifiedItem]) -> bool:
    s = {_semantic_marker_tuple(g.item.description) for g in group}
    return len(s) > 1


def _unit_domain_mismatch(ci: ClassifiedItem) -> bool:
    sig = extract_spec_signature(ci.item.description, merge_tags=_merge_tags(ci.item))
    tags = sorted(t for t in (sig.get("type_tags") or []) if t in UNIT_DOMAIN_TAGS)
    if not tags:
        return False
    tag = tags[0]
    _, _cu, dim = to_canonical(float(ci.item.qty), ci.item.unit)
    if tag in ("bolt", "nut", "washer"):
        return dim != "count"
    if tag == "wire":
        return dim != "length_m"
    if tag in ("oil", "grease"):
        return dim != "volume_L"
    if tag == "paint":
        if dim == "volume_L":
            return False
        if dim == "count":
            d = (ci.item.description or "").lower()
            if any(k in d for k in ("spray", "can", "tube", "aerosol")):
                return False
        return True
    return False


def _hierarchy_conflict(ci: ClassifiedItem, lookup: Dict[str, ClassifiedItem]) -> bool:
    code = ci.item_code.strip()
    seen_parents: Set[str] = set()
    cur: Any = ci.item.parent
    hops = 0
    limit = max(len(lookup) + 2, 8)
    while cur is not None and hops < limit:
        hops += 1
        p = str(cur).strip()
        if not p or p.upper() == "FINAL":
            break
        if p == code:
            return True
        if p in seen_parents:
            return True
        seen_parents.add(p)
        nxt = lookup.get(p)
        if nxt is None:
            break
        cur = nxt.item.parent
    return False


def _qty_variance_policy(qs: List[float]) -> Tuple[bool, str, float]:
    if not qs:
        return False, "qty_conflict", 0.0
    if len(qs) == 1:
        return True, "single", float(qs[0])
    mx = max(qs)
    mn = min(qs)
    if mx <= 0:
        return False, "qty_conflict", 0.0
    spread = (mx - mn) / mx
    if spread <= 0.02:
        return True, "dedupe_max", mx
    return False, "qty_conflict", 0.0


def _snapshot_original(ci: ClassifiedItem) -> List[Dict[str, Any]]:
    ms = ci.item.merge_source_items
    if ms:
        return list(ms)
    return [
        {
            "item_code": ci.item_code.strip(),
            "description": ci.item.description,
            "qty": ci.item.qty,
            "parent": ci.item.parent,
        }
    ]


def _merge_classified_qty_max(
    group: List[ClassifiedItem],
    merge_type_label: str,
    mx_qty: float,
) -> ClassifiedItem:
    max_candidates = [g for g in group if abs(float(g.item.qty) - mx_qty) < 1e-9]
    base_ci = sorted(
        max_candidates,
        key=lambda g: (-len(g.item.description or ""), g.item.description or ""),
    )[0]
    ia = base_ci.item
    merged_sources: List[Dict[str, Any]] = []
    for g in group:
        merged_sources.extend(_snapshot_original(g))

    new_item = replace(
        ia,
        qty=mx_qty,
        merge_source_items=merged_sources,
        merge_type=merge_type_label,
    )
    confs = [c.confidence or 0 for c in group if c.confidence is not None]
    min_conf = min(confs) if confs else base_ci.confidence
    ph = any(c.is_phantom for c in group)
    cons = any(c.is_consumable for c in group)
    tx: List[str] = []
    for c in group:
        for t in c.transformation_applied or []:
            if t not in tx:
                tx.append(t)
    return ClassifiedItem(
        item=new_item,
        assembly_code=base_ci.assembly_code,
        assembly_name=base_ci.assembly_name,
        confidence=min_conf if min_conf is not None else base_ci.confidence,
        reason=base_ci.reason,
        is_phantom=ph,
        is_consumable=cons,
        transformation_applied=tx,
    )


def _spec_conflict_codes(working: List[ClassifiedItem]) -> Set[str]:
    """Root-based: strip_suffix(item_code) defines root; conflict if same resolved code has multiple specs."""
    bad: Set[str] = set()
    by_root: Dict[str, List[ClassifiedItem]] = defaultdict(list)
    for ci in working:
        by_root[_root_code(ci.item_code)].append(ci)
    for _root, grp in by_root.items():
        by_res: Dict[str, List[ClassifiedItem]] = defaultdict(list)
        for c in grp:
            by_res[c.item_code.strip()].append(c)
        for code, sub in by_res.items():
            keys = {_spec_key_from_ci(x) for x in sub}
            if len(keys) > 1:
                bad.add(code)
    return bad


def _row_contract(
    ci: ClassifiedItem,
    status: str,
    reason: str,
    severity: str,
    non_material: bool,
    reason_chain: List[str],
    *,
    action: str,
    rule_applied: str,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    sig = extract_spec_signature(ci.item.description, merge_tags=_merge_tags(ci.item))
    row: Dict[str, Any] = {
        "item_code": ci.item_code.strip(),
        "parent": _parent_norm(ci.item.parent),
        "status": status,
        "reason": reason,
        "severity": severity,
        "non_material": non_material,
        "spec_signature": sig,
        "original_rows": _snapshot_original(ci),
        "transformations": list(ci.transformation_applied or []),
        "reason_chain": list(reason_chain),
        "final_decision": {
            "action": action,
            "rule_applied": rule_applied,
            "confidence": "deterministic",
        },
        "audit_trace": {
            "source_rows": list(ci.item.merge_source_items or []),
            "transformations": list(ci.transformation_applied or []),
            "decisions": list(reason_chain),
            "preclean_flag": getattr(ci.item, "preclean_flag", None),
        },
    }
    if extra:
        row.update(extra)
    return row


def _synthetic_invalid_parent_contract(pcode: str) -> Dict[str, Any]:
    """Audit row for a missing parent code (no EBOM line for that assembly)."""
    p = pcode.strip()
    return {
        "item_code": p,
        "parent": "FINAL",
        "status": "quarantined",
        "reason": "invalid_parent",
        "severity": "HIGH",
        "non_material": False,
        "spec_signature": {},
        "original_rows": [],
        "transformations": [],
        "reason_chain": ["invalid_parent", "referenced_parent_not_in_bom"],
        "final_decision": {
            "action": "quarantined",
            "rule_applied": "parent",
            "confidence": "deterministic",
        },
        "audit_trace": {
            "source_rows": [],
            "transformations": [],
            "decisions": ["invalid_parent:root"],
            "preclean_flag": None,
        },
        "synthetic": True,
        "issue_tier": "root",
        "blocks_erp": True,
    }


def _cross_parent_duplicate_warnings(classified: List[ClassifiedItem]) -> List[Dict[str, Any]]:
    """Same root + same spec under multiple parents — high audit visibility; does not set block_erp."""
    groups: Dict[Tuple[str, str], Set[str]] = defaultdict(set)
    for ci in classified:
        root = _root_code(ci.item_code)
        sk = _spec_key_from_ci(ci)
        groups[(root, sk)].add(_parent_norm(ci.item.parent))
    out: List[Dict[str, Any]] = []
    for (root, sk), parents in sorted(groups.items()):
        if len(parents) <= 1:
            continue
        codes = sorted(
            {
                c.item_code.strip()
                for c in classified
                if _root_code(c.item_code) == root and _spec_key_from_ci(c) == sk
            }
        )
        out.append(
            {
                "reason": "cross_parent_duplicate",
                "severity": "MEDIUM",
                "audit_severity": "HIGH",
                "ui_badge": "⚠ Needs review",
                "root_item_code": root,
                "spec_key": sk,
                "parents": sorted(parents),
                "item_codes": codes,
            }
        )
    return out


def build_input_qty_by_root(items: List[EBOMItem]) -> Dict[str, float]:
    """Sum canonical qty per root item_code (pre-normalize snapshot)."""
    tot: Dict[str, float] = defaultdict(float)
    for it in items:
        root = _root_code(it.item_code)
        q, _, _ = to_canonical(float(it.qty), it.unit)
        tot[root] += q
    return dict(tot)


def build_input_rows_by_root(items: List[EBOMItem]) -> Dict[str, int]:
    """Row count per root before normalize (for qty drift: only compare when counts match output)."""
    cnt: Dict[str, int] = defaultdict(int)
    for it in items:
        cnt[_root_code(it.item_code)] += 1
    return dict(cnt)


def _merged_roots_skip_drift(norm_report: Optional[Dict[str, Any]]) -> Set[str]:
    s: Set[str] = set()
    for m in (norm_report or {}).get("merged_items") or []:
        ic = (m.get("item_code") or "").strip()
        if ic:
            s.add(ic)
    rn = (norm_report or {}).get("renormalize_pass") or {}
    for m in rn.get("merged_items") or []:
        ic = (m.get("item_code") or "").strip()
        if ic:
            s.add(ic)
    return s


def _quantity_drift_apply(
    classified: List[ClassifiedItem],
    input_qty_by_root: Dict[str, float],
    input_rows_by_root: Dict[str, int],
    normalization_report: Optional[Dict[str, Any]],
) -> Tuple[List[ClassifiedItem], List[Dict[str, Any]], List[str], List[Dict[str, Any]]]:
    """Drop rows whose root has >2% qty change vs input (excluding merged roots); emit HIGH quarantine."""
    skip = _merged_roots_skip_drift(normalization_report)
    out_tot: Dict[str, float] = defaultdict(float)
    out_rows: Dict[str, int] = defaultdict(int)
    for ci in classified:
        r = _root_code(ci.item_code)
        q, _, _ = to_canonical(float(ci.item.qty), ci.item.unit)
        out_tot[r] += q
        out_rows[r] += 1
    bad_roots: Set[str] = set()
    tol = 0.02
    for root, in_q in input_qty_by_root.items():
        if root in skip:
            continue
        if input_rows_by_root.get(root, 0) != out_rows.get(root, 0):
            continue
        o_q = out_tot.get(root, 0.0)
        denom = max(abs(in_q), abs(o_q), 1e-12)
        if abs(in_q - o_q) / denom > tol:
            bad_roots.add(root)
    if not bad_roots:
        return classified, [], [], []
    quarantine_new: List[Dict[str, Any]] = []
    decisions: List[str] = []
    rows_new: List[Dict[str, Any]] = []
    for ci in classified:
        if _root_code(ci.item_code) not in bad_roots:
            continue
        decisions.append(f"quantity_drift:{ci.item_code}")
        quarantine_new.append(
            {
                "item_code": ci.item_code,
                "reason": "quantity_drift",
                "severity": "HIGH",
                "detail": "input_vs_output_qty_mismatch",
            }
        )
        rows_new.append(
            _row_contract(
                ci,
                "quarantined",
                "quantity_drift",
                "HIGH",
                False,
                ["quantity_drift"],
                action="quarantined",
                rule_applied="integrity",
            )
        )
    surviving = [c for c in classified if _root_code(c.item_code) not in bad_roots]
    return surviving, quarantine_new, decisions, rows_new


def post_resolution_validation(
    classified: List[ClassifiedItem],
    *,
    resolution_report: Optional[Dict[str, Any]] = None,
    input_qty_by_root: Optional[Dict[str, float]] = None,
    input_rows_by_root: Optional[Dict[str, int]] = None,
    normalization_report: Optional[Dict[str, Any]] = None,
) -> Tuple[List[ClassifiedItem], Dict[str, Any]]:
    """
    Final gate before MBOM: duplicate (parent, item_code), mixed units per item_code, orphan parent.
    """
    del resolution_report
    ui_warnings = _cross_parent_duplicate_warnings(classified)
    decisions: List[str] = []
    quarantine_new: List[Dict[str, Any]] = []
    rows_new: List[Dict[str, Any]] = []
    working = list(classified)
    drop_ids: Set[int] = set()

    for ci in working:
        p = ci.item.parent
        if p is not None and str(p).strip().upper() == "UNASSIGNED":
            decisions.append(f"auto_parent_assigned:FINAL:{ci.item_code}")
            ci.item = replace(ci.item, parent=None)

    pidx: Dict[Tuple[str, str], List[ClassifiedItem]] = defaultdict(list)
    for ci in working:
        pidx[(_parent_norm(ci.item.parent), ci.item_code.strip())].append(ci)
    for key in sorted(pidx.keys()):
        grp = pidx[key]
        if len(grp) > 1:
            decisions.append(f"post_resolution_failure:duplicate_pair:{key}")
            for c in grp:
                if id(c) in drop_ids:
                    continue
                drop_ids.add(id(c))
                quarantine_new.append(
                    {
                        "item_code": c.item_code,
                        "reason": "post_resolution_failure",
                        "severity": "HIGH",
                        "detail": "duplicate_parent_item_code",
                    }
                )
                rows_new.append(
                    _row_contract(
                        c,
                        "quarantined",
                        "post_resolution_failure",
                        "HIGH",
                        False,
                        ["post_resolution_failure"],
                        action="quarantined",
                        rule_applied="safety",
                    )
                )

    survivors = [c for c in working if id(c) not in drop_ids]
    code_units: Dict[str, Set[str]] = defaultdict(set)
    for c in survivors:
        _, cu, _ = to_canonical(float(c.item.qty), c.item.unit)
        code_units[c.item_code.strip()].add(cu)
    bad_mixed = {code for code, us in code_units.items() if len(us) > 1}
    for c in working:
        if id(c) in drop_ids:
            continue
        if c.item_code.strip() in bad_mixed:
            drop_ids.add(id(c))
            decisions.append(f"post_resolution_failure:mixed_units:{c.item_code}")
            quarantine_new.append(
                {
                    "item_code": c.item_code,
                    "reason": "post_resolution_failure",
                    "severity": "HIGH",
                    "detail": "mixed_units_same_item_code",
                }
            )
            rows_new.append(
                _row_contract(
                    c,
                    "quarantined",
                    "post_resolution_failure",
                    "HIGH",
                    False,
                    ["mixed_units"],
                    action="quarantined",
                    rule_applied="safety",
                )
            )

    survivors = [c for c in working if id(c) not in drop_ids]
    valid_codes = {c.item_code.strip() for c in survivors}
    missing_parents: Dict[str, List[ClassifiedItem]] = defaultdict(list)
    for c in survivors:
        if id(c) in drop_ids:
            continue
        p = _parent_norm(c.item.parent)
        if p != "FINAL" and p not in valid_codes:
            missing_parents[p].append(c)

    for pcode in sorted(missing_parents.keys()):
        quarantine_new.append(
            {
                "item_code": pcode,
                "reason": "invalid_parent",
                "severity": "HIGH",
                "detail": "referenced_parent_not_in_bom",
                "synthetic": True,
            }
        )
        rows_new.append(_synthetic_invalid_parent_contract(pcode))
        for c in missing_parents[pcode]:
            decisions.append(f"parent_unresolved:{c.item_code}@{pcode}")
            quarantine_new.append(
                {
                    "item_code": c.item_code,
                    "reason": "parent_unresolved",
                    "severity": "MEDIUM",
                    "parent": pcode,
                }
            )
            rows_new.append(
                _row_contract(
                    c,
                    "valid",
                    "parent_unresolved",
                    "MEDIUM",
                    False,
                    ["parent_unresolved", f"missing_parent_ref:{pcode}"],
                    action="warning",
                    rule_applied="parent",
                )
            )

    out = [c for c in working if id(c) not in drop_ids]

    if input_qty_by_root is not None:
        out, drift_q, drift_d, drift_r = _quantity_drift_apply(
            out,
            input_qty_by_root,
            input_rows_by_root or {},
            normalization_report,
        )
        quarantine_new.extend(drift_q)
        decisions.extend(drift_d)
        rows_new.extend(drift_r)

    post_blocks = any(quarantine_entry_blocks_erp(q) for q in quarantine_new)
    _min_post = compute_minimal_blocking_blockers(quarantine_new, None)
    _brp, _fop, _ffp, _qfop = finalize_blocking_reasons_v24(_min_post, quarantine_new, None)
    for w in ui_warnings:
        decisions.append(
            f"cross_parent_duplicate:{w.get('root_item_code', '')}:{','.join(w.get('parents') or [])}"
        )
    return out, {
        "quarantined": quarantine_new,
        "decisions": decisions,
        "blocking_reasons": _brp,
        "fix_order": _fop,
        "fix_this_first": _ffp,
        "quick_fix_order": _qfop,
        "block_erp": post_blocks,
        "rows": rows_new,
        "ui_warnings": ui_warnings,
    }


def apply_production_safety(
    classified: List[ClassifiedItem],
    *,
    normalization_report: Optional[Dict[str, Any]] = None,
    resolution_report: Optional[Dict[str, Any]] = None,
) -> Tuple[List[ClassifiedItem], Dict[str, Any]]:
    decisions: List[str] = []
    audit_log: Dict[str, Any] = {
        "normalization_summary": {
            "merged_items_count": len((normalization_report or {}).get("merged_items") or []),
            "conflicts_count": len((normalization_report or {}).get("conflicts") or []),
        },
        "resolution_summary": {
            "groups": len((resolution_report or {}).get("groups") or []),
            "quarantined_count": len((resolution_report or {}).get("quarantined") or []),
            "quantity_collapses": (resolution_report or {}).get("quantity_equivalence_collapses") or [],
        },
        "safety_steps": [],
    }

    contract_rows: List[Dict[str, Any]] = []
    excluded_nm: List[Dict[str, Any]] = []
    quarantined: List[Dict[str, Any]] = []

    working = list(classified)

    # 1) Non-material — excluded, no ERP block
    kept: List[ClassifiedItem] = []
    for ci in working:
        if _is_non_material(ci.item_code):
            decisions.append(f"non_material_exclude:{ci.item_code}")
            rc = ["non_material"]
            row = _row_contract(
                ci,
                "excluded",
                "non_material_bypass",
                "LOW",
                True,
                rc,
                action="excluded",
                rule_applied="safety",
            )
            excluded_nm.append(row)
            contract_rows.append(row)
        else:
            kept.append(ci)
    working = kept
    decisions.append(f"non_material_excluded_count:{len(excluded_nm)}")

    # 1b) Current type_tags must intersect original_type_tags (pipeline drift)
    td_ok: List[ClassifiedItem] = []
    for ci in working:
        orig = set(getattr(ci.item, "original_type_tags", None) or ())
        if not orig:
            td_ok.append(ci)
            continue
        sig = extract_spec_signature(ci.item.description or "", merge_tags=_merge_tags(ci.item))
        curr = set(sig.get("type_tags") or [])
        if curr & orig:
            td_ok.append(ci)
            continue
        if _type_tag_families(orig) & _type_tag_families(curr):
            td_ok.append(ci)
            continue
        decisions.append(f"type_tag_drift:{ci.item_code}")
        quarantined.append(
            {"item_code": ci.item_code, "reason": "type_tag_drift", "severity": "HIGH"}
        )
        contract_rows.append(
            _row_contract(
                ci,
                "quarantined",
                "type_tag_drift",
                "HIGH",
                False,
                ["type_tag_drift"],
                action="quarantined",
                rule_applied="spec",
            )
        )
    working = td_ok

    # 2) Unclassified material (strict: ignore CSV category)
    assembly_soft_contract_ids: Set[int] = set()
    uq_ok: List[ClassifiedItem] = []
    for ci in working:
        if (ci.assembly_code or "").strip() == "UN-ASSY":
            decisions.append(f"assembly_soft_fallback:{ci.item_code}")
            assembly_soft_contract_ids.add(id(ci))
            contract_rows.append(
                _row_contract(
                    ci,
                    "valid",
                    "assembly_unknown",
                    "MEDIUM",
                    False,
                    ["assembly_unknown", "classification:UN-ASSY"],
                    action="valid",
                    rule_applied="safety",
                    extra={
                        "ui_flag": "Needs classification",
                        "type": "assembly_unknown",
                        "classification": "UN-ASSY",
                        "issue_tier": "informational",
                        "blocks_erp": False,
                    },
                )
            )
            uq_ok.append(ci)
            continue
        sig = extract_spec_signature(ci.item.description, merge_tags=_merge_tags(ci.item))
        tags = sig.get("type_tags") or []
        unclassified = (ci.assembly_code or "").strip() == "UN-001" or len(tags) == 0
        if unclassified:
            decisions.append(f"unclassified_material:{ci.item_code}")
            quarantined.append(
                {"item_code": ci.item_code, "reason": "unclassified_material", "severity": "HIGH"}
            )
            contract_rows.append(
                _row_contract(
                    ci,
                    "quarantined",
                    "unclassified_material",
                    "HIGH",
                    False,
                    ["unclassified_material"],
                    action="quarantined",
                    rule_applied="safety",
                )
            )
        else:
            uq_ok.append(ci)
    working = uq_ok

    # 3) __NS unresolved namespace
    ns_ok: List[ClassifiedItem] = []
    for ci in working:
        if "__NS" in (ci.item_code or ""):
            pn = _parent_norm(ci.item.parent)
            sev = "MEDIUM" if pn == "FINAL" else "HIGH"
            decisions.append(f"unresolved_namespace:{ci.item_code}:{sev}")
            quarantined.append(
                {
                    "item_code": ci.item_code,
                    "reason": "unresolved_namespace",
                    "severity": sev,
                }
            )
            contract_rows.append(
                _row_contract(
                    ci,
                    "quarantined",
                    "unresolved_namespace",
                    sev,
                    False,
                    ["unresolved_namespace"],
                    action="quarantined",
                    rule_applied="safety",
                )
            )
        else:
            ns_ok.append(ci)
    working = ns_ok

    lookup: Dict[str, ClassifiedItem] = {ci.item_code.strip(): ci for ci in working}

    # 4) Hierarchy
    hi_ok: List[ClassifiedItem] = []
    for ci in working:
        if _hierarchy_conflict(ci, lookup):
            decisions.append(f"hierarchy_conflict:{ci.item_code}")
            quarantined.append(
                {"item_code": ci.item_code, "reason": "hierarchy_conflict", "severity": "HIGH"}
            )
            contract_rows.append(
                _row_contract(
                    ci,
                    "quarantined",
                    "hierarchy_conflict",
                    "HIGH",
                    False,
                    ["hierarchy_conflict"],
                    action="quarantined",
                    rule_applied="parent",
                )
            )
        else:
            hi_ok.append(ci)
    working = hi_ok

    lookup = {ci.item_code.strip(): ci for ci in working}

    # 5) Spec conflict (original_item_code / resolved code uniformity)
    spec_bad = _spec_conflict_codes(working)
    spec_ok: List[ClassifiedItem] = []
    for ci in working:
        if ci.item_code.strip() in spec_bad:
            decisions.append(f"spec_conflict:{ci.item_code}")
            quarantined.append(
                {"item_code": ci.item_code, "reason": "spec_conflict", "severity": "HIGH"}
            )
            contract_rows.append(
                _row_contract(
                    ci,
                    "quarantined",
                    "spec_conflict",
                    "HIGH",
                    False,
                    ["spec_conflict"],
                    action="quarantined",
                    rule_applied="spec",
                )
            )
        else:
            spec_ok.append(ci)
    working = spec_ok

    lookup = {ci.item_code.strip(): ci for ci in working}

    # 6) Duplicate merge: same (parent, item_code); spec already uniform per item_code
    pair_map: Dict[Tuple[str, str], List[ClassifiedItem]] = defaultdict(list)
    for ci in working:
        pair_map[(_parent_norm(ci.item.parent), ci.item_code.strip())].append(ci)

    merged_output: List[ClassifiedItem] = []
    merged_row_ids: Set[int] = set()
    for key in sorted(pair_map.keys(), key=lambda k: (k[0], k[1])):
        group = pair_map[key]
        pp, ic = key
        group = sorted(group, key=lambda g: (g.item.description or "", id(g.item)))
        if len(group) == 1:
            merged_output.append(group[0])
            continue
        sk0 = _spec_key_from_ci(group[0])
        if not all(_spec_key_from_ci(g) == sk0 for g in group):
            decisions.append(f"duplicate_parent_pair_quarantine:{pp}/{ic}")
            for c in group:
                quarantined.append(
                    {
                        "item_code": c.item_code,
                        "reason": "duplicate_under_parent",
                        "severity": "HIGH",
                    }
                )
                contract_rows.append(
                    _row_contract(
                        c,
                        "quarantined",
                        "duplicate_under_parent",
                        "HIGH",
                        False,
                        ["duplicate_different_spec"],
                        action="quarantined",
                        rule_applied="spec",
                    )
                )
            continue
        if not _type_tags_consistent(group):
            decisions.append(f"semantic_type_tags_mismatch:{pp}/{ic}")
            for c in group:
                quarantined.append(
                    {
                        "item_code": c.item_code,
                        "reason": "semantic_merge_conflict",
                        "severity": "HIGH",
                    }
                )
                contract_rows.append(
                    _row_contract(
                        c,
                        "quarantined",
                        "semantic_merge_conflict",
                        "HIGH",
                        False,
                        ["semantic_type_tags_mismatch"],
                        action="quarantined",
                        rule_applied="spec",
                    )
                )
            continue
        if _domain_pair_conflict(group):
            decisions.append(f"semantic_domain_tokens:{pp}/{ic}")
            for c in group:
                quarantined.append(
                    {
                        "item_code": c.item_code,
                        "reason": "semantic_merge_conflict",
                        "severity": "HIGH",
                    }
                )
                contract_rows.append(
                    _row_contract(
                        c,
                        "quarantined",
                        "semantic_merge_conflict",
                        "HIGH",
                        False,
                        ["semantic_domain_conflict"],
                        action="quarantined",
                        rule_applied="spec",
                    )
                )
            continue
        if _semantic_markers_differ(group):
            decisions.append(f"semantic_markers_mismatch:{pp}/{ic}")
            for c in group:
                quarantined.append(
                    {
                        "item_code": c.item_code,
                        "reason": "semantic_merge_conflict",
                        "severity": "HIGH",
                    }
                )
                contract_rows.append(
                    _row_contract(
                        c,
                        "quarantined",
                        "semantic_merge_conflict",
                        "HIGH",
                        False,
                        ["semantic_markers_mismatch"],
                        action="quarantined",
                        rule_applied="spec",
                    )
                )
            continue
        qtys = [float(g.item.qty) for g in group]
        ok_m, label, mxq = _qty_variance_policy(qtys)
        if not ok_m:
            decisions.append(f"qty_conflict:{pp}/{ic}")
            for c in group:
                quarantined.append(
                    {"item_code": c.item_code, "reason": "qty_conflict", "severity": "HIGH"}
                )
                contract_rows.append(
                    _row_contract(
                        c,
                        "quarantined",
                        "qty_conflict",
                        "HIGH",
                        False,
                        ["qty_conflict"],
                        action="quarantined",
                        rule_applied="qty",
                    )
                )
            continue
        merged = _merge_classified_qty_max(group, label, mxq)
        decisions.append(f"duplicate_merged:{pp}/{ic} count={len(group)} policy={label}")
        rc = ["merged", label]
        row = _row_contract(
            merged,
            "valid",
            "merged_duplicate",
            "LOW",
            False,
            rc,
            action="merged",
            rule_applied="qty",
        )
        contract_rows.append(row)
        merged_row_ids.add(id(merged))
        merged_output.append(merged)

    working = merged_output

    # 6b) Unit domain mismatch (typed items only)
    ud_ok: List[ClassifiedItem] = []
    for ci in working:
        if _unit_domain_mismatch(ci):
            decisions.append(f"unit_domain_mismatch:{ci.item_code}")
            quarantined.append(
                {"item_code": ci.item_code, "reason": "unit_domain_mismatch", "severity": "HIGH"}
            )
            contract_rows.append(
                _row_contract(
                    ci,
                    "quarantined",
                    "unit_domain_mismatch",
                    "HIGH",
                    False,
                    ["unit_domain_mismatch"],
                    action="quarantined",
                    rule_applied="safety",
                )
            )
        else:
            ud_ok.append(ci)
    working = ud_ok

    # 7) Quantity: block only non-positive qty (no median/spread heuristics)
    by_code_q: Dict[str, List[float]] = defaultdict(list)
    for ci in working:
        by_code_q[ci.item_code.strip()].append(float(ci.item.qty))
    bad_codes: Set[str] = set()
    for code, qs in by_code_q.items():
        if any(q <= 0 for q in qs):
            bad_codes.add(code)
            decisions.append(f"quantity_anomaly_nonpositive:{code}")

    qty_ok: List[ClassifiedItem] = []
    for ci in working:
        if ci.item_code.strip() in bad_codes:
            quarantined.append(
                {"item_code": ci.item_code, "reason": "quantity_anomaly", "severity": "HIGH"}
            )
            contract_rows.append(
                _row_contract(
                    ci,
                    "quarantined",
                    "quantity_anomaly",
                    "HIGH",
                    False,
                    ["quantity_anomaly"],
                    action="quarantined",
                    rule_applied="qty",
                )
            )
        else:
            qty_ok.append(ci)
    working = qty_ok

    # Orphan parent runs in post_resolution_validation (final gate)

    for ci in working:
        if id(ci) in merged_row_ids:
            continue
        if id(ci) in assembly_soft_contract_ids:
            continue
        contract_rows.append(
            _row_contract(
                ci,
                "valid",
                "passed",
                "LOW",
                False,
                ["production_safety_ok"],
                action="valid",
                rule_applied="safety",
            )
        )

    audit_log["safety_steps"] = decisions
    audit_log["excluded_non_material"] = excluded_nm
    audit_log["quarantined"] = quarantined

    resolution_block = bool((resolution_report or {}).get("block_erp"))
    qty_block = bool(((resolution_report or {}).get("quantity_safety") or {}).get("block_erp"))
    safety_blocks = any(quarantine_entry_blocks_erp(q) for q in quarantined)
    block_erp = resolution_block or qty_block or safety_blocks

    _minimal_ps = compute_minimal_blocking_blockers(quarantined, resolution_report)
    blocking_reasons, fix_order, fix_this_first, quick_fix_order = finalize_blocking_reasons_v24(
        _minimal_ps,
        quarantined,
        resolution_report,
    )

    report: Dict[str, Any] = {
        "rows": contract_rows,
        "excluded_non_material": excluded_nm,
        "quarantined": quarantined,
        "decisions": decisions,
        "block_erp": block_erp,
        "blocking_reasons": blocking_reasons,
        "fix_order": fix_order,
        "fix_this_first": fix_this_first,
        "quick_fix_order": quick_fix_order,
        "block_erp_safety_only": safety_blocks,
        "resolution_block_erp": resolution_block,
        "audit_log": audit_log,
    }
    return working, report


def export_audit_json(safety_report: Dict[str, Any]) -> str:
    return json.dumps(safety_report.get("audit_log") or {}, indent=2, default=str)
