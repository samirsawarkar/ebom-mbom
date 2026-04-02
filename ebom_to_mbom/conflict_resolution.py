"""
Fully deterministic, rule-based conflict resolution (no ML, no probabilistic merge).
Quantity equivalence collapse runs before spec / parent / unit resolution.

No __r1/__r2-style suffixes — ambiguity yields quarantine (excluded from output).
ERP blocking uses only HIGH-severity quarantines.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .models import EBOMItem
from .normalization import (
    _dimensions_compatible,
    _merge_categories,
    _norm_parent,
    _pick_description,
    _qty_merge_decision,
    _snapshot,
    _unit_base,
    description_similarity,
    to_canonical,
)

_SIM_AVG_MIN = 0.75
_SIM_MAX_MIN = 0.90
_QTY_EQ_TOL = 0.02

_TAG_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("oil", ("oil",)),
    ("grease", ("grease",)),
    ("lubricant", ("lubrication", "lube")),
    ("breaker", ("mcb", "miniature circuit", "circuit breaker", "breaker")),
    ("contactor", ("contactor",)),
    ("plc", ("programmable logic", "plc", "controller")),
    ("bolt", ("bolt",)),
    ("nut", ("nut",)),
    ("washer", ("washer",)),
    ("wire", ("copper wiring", "copper wire", "pvc cable", "mm2", "mm²")),
    ("paint", ("primer", "paint")),
    (
        "structural",
        (
            "steel",
            "sheet",
            "ms",
            "aluminum",
            "extrusion",
            "bracket",
            "angle iron",
            "enclosure",
            "din rail",
            "cable duct",
            "gland",
            "encoder",
            "proximity",
            "capacitor",
            "inductor",
            "mosfet",
            "ferrule",
            "terminal block",
            "cooling fan",
            "gear reducer",
            "emergency stop",
            "push-button",
            "power supply",
            "label",
            "sticker",
            "zip tie",
            "cable tie",
            "motor",
            "induction",
            "reducer",
            "control panel",
            "panel assembly",
            "relay",
            "gate driver",
            "driver ic",
            "hcpl",
        ),
    ),
]

_EXCLUSIVE_ORDER = (
    "oil",
    "grease",
    "breaker",
    "contactor",
    "plc",
    "bolt",
    "nut",
    "washer",
    "wire",
    "paint",
    "structural",
)



def extract_spec_signature(
    description: str,
    merge_tags: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    raw = description or ""
    d = raw.lower()
    tags: Set[str] = set()
    for name, kws in _TAG_RULES:
        if any(kw in d for kw in kws):
            tags.add(name)
    if re.search(r"\boil\b", d):
        tags.add("oil")
    if "grease" in d:
        tags.add("grease")
    # Wire: phrase-based only; block harness/connector/assembly false positives.
    _wire_phrase = any(
        p in d for p in ("copper wire", "copper wiring", "electrical wire", "pvc cable", "mm2", "mm²")
    )
    _wire_cable = "cable" in d and "tie" not in d and "duct" not in d and "gland" not in d
    if (_wire_phrase or _wire_cable) and not any(
        x in d for x in ("connector", "harness", "assembly")
    ):
        tags.add("wire")
    if merge_tags:
        for m in merge_tags:
            if m:
                tags.add(str(m).strip())

    type_tags = sorted(tags)

    primary = "unknown"
    for ex in _EXCLUSIVE_ORDER:
        if ex in tags:
            primary = ex
            break

    out: Dict[str, Any] = {"type": primary, "type_tags": type_tags}

    m = re.search(r"(\d+(?:\.\d+)?)\s*A\b", raw, re.I)
    if m:
        v = float(m.group(1))
        out["amp"] = int(v) if v == int(v) else v

    if re.search(r"\b1\s*P\b", d) or re.search(r"(?<![A-Z0-9])1P(?![A-Z0-9])", raw, re.I):
        out["pole"] = 1
    elif re.search(r"\b3\s*P\b", d) or re.search(r"(?<![A-Z0-9])3P(?![A-Z0-9])", raw, re.I):
        out["pole"] = 3

    m = re.search(r"(\d+(?:\.\d+)?)\s*mm\b", raw, re.I)
    if m:
        out["size_mm"] = float(m.group(1))

    m = re.search(r"(?i)\bM\s*(\d+)\b", raw)
    if m:
        out["thread"] = f"M{m.group(1)}"

    m = re.search(r"(\d+)\s*(?:I/O|IO)\b", raw, re.I)
    if m:
        out["io"] = int(m.group(1))

    m = re.search(r"(\d+(?:\.\d+)?)\s*kW\b", raw, re.I)
    if m:
        out["kw"] = float(m.group(1))

    return out


def apply_original_type_tags(items: List[EBOMItem]) -> List[EBOMItem]:
    """Freeze extract_spec type_tags on each row before normalize (for drift checks)."""
    out: List[EBOMItem] = []
    for it in items:
        if getattr(it, "original_type_tags", None) is not None:
            out.append(it)
            continue
        mt = getattr(it, "preclean_extra_tags", None)
        sig = extract_spec_signature(it.description or "", merge_tags=mt)
        ot = tuple(sorted(sig.get("type_tags") or []))
        out.append(replace(it, original_type_tags=ot))
    return out


def _merge_original_tags_pair(a: EBOMItem, b: EBOMItem) -> Tuple[str, ...]:
    oa = set(getattr(a, "original_type_tags", None) or ())
    ob = set(getattr(b, "original_type_tags", None) or ())
    if not oa:
        return tuple(sorted(ob))
    if not ob:
        return tuple(sorted(oa))
    return tuple(sorted(oa & ob))


def _fingerprint(sig: Dict[str, Any]) -> Tuple[Any, ...]:
    tt = tuple(sig.get("type_tags") or [])
    return (
        tt,
        sig.get("thread"),
        sig.get("amp"),
        sig.get("pole"),
        sig.get("size_mm"),
        sig.get("io"),
        sig.get("kw"),
    )


def _is_no_spec(fp: Tuple[Any, ...]) -> bool:
    tt, th, amp, pole, sm, io, kw = fp
    structural = any(v is not None for v in (th, amp, pole, sm, io, kw))
    if structural:
        return False
    return len(tt) == 0


def _slug(s: str, max_len: int = 24) -> str:
    t = re.sub(r"[^a-zA-Z0-9]+", "_", (s or "").strip()).strip("_")
    return (t[:max_len] or "x").upper()


def _fp_slug(fp: Tuple[Any, ...]) -> str:
    if _is_no_spec(fp):
        return "NS"
    tt, th, amp, pole, sm, io, kw = fp
    parts: List[str] = []
    if tt:
        parts.append(_slug("_".join(tt), 20))
    if th:
        parts.append(str(th).upper().replace(" ", ""))
    if amp is not None:
        ai = int(amp) if isinstance(amp, float) and amp == int(amp) else amp
        parts.append(f"{ai}A")
    if pole is not None:
        parts.append(f"{pole}P")
    if sm is not None:
        parts.append(f"MM{str(sm).replace('.', '_')}")
    if io is not None:
        parts.append(f"IO{io}")
    if kw is not None:
        parts.append(f"KW{str(kw).replace('.', '_')}")
    return "__".join(parts)[:56] if parts else "NS"


def _item_to_dict(it: EBOMItem) -> Dict[str, Any]:
    return it.to_dict()


def _canonicalize_row(it: EBOMItem) -> EBOMItem:
    q, u, _ = to_canonical(it.qty, it.unit)
    if q == it.qty and u == it.unit:
        return it
    return replace(it, qty=q, unit=u)


def _within_qty_tol(a: float, b: float) -> bool:
    denom = max(abs(a), abs(b), 1e-12)
    return abs(a - b) / denom < _QTY_EQ_TOL


def _tags_allow_qty_collapse(d1: str, d2: str) -> bool:
    """Do not collapse incompatible fluids (oil vs grease) even if qty/units align."""
    t1 = set(extract_spec_signature(d1).get("type_tags") or [])
    t2 = set(extract_spec_signature(d2).get("type_tags") or [])
    if "oil" in t1 and "grease" in t2:
        return False
    if "grease" in t1 and "oil" in t2:
        return False
    return True


def _pair_may_qty_collapse(ri: EBOMItem, rj: EBOMItem) -> bool:
    """
    Same dimension, qty equivalent, different raw unit spellings (unit-conversion duplicates).
    Same-unit rows are never collapsed here (avoids merging e.g. M8 vs M10 both 10 pcs).
    """
    qa, _, da = to_canonical(ri.qty, ri.unit)
    qb, _, db = to_canonical(rj.qty, rj.unit)
    if da != db:
        return False
    if not _within_qty_tol(qa, qb):
        return False
    if _unit_base(ri.unit) == _unit_base(rj.unit):
        return False
    return _tags_allow_qty_collapse(ri.description, rj.description)


def _cluster_qty_equivalent(rows: List[EBOMItem]) -> List[List[EBOMItem]]:
    n = len(rows)
    if n <= 1:
        return [rows]
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    for i in range(n):
        for j in range(i + 1, n):
            if _pair_may_qty_collapse(rows[i], rows[j]):
                union(i, j)
    buckets: Dict[int, List[EBOMItem]] = defaultdict(list)
    for i in range(n):
        buckets[find(i)].append(rows[i])
    return list(buckets.values())


def _categories_ok_for_collapse(rows: List[EBOMItem]) -> bool:
    filled = [(r.category or "").strip() for r in rows if (r.category or "").strip()]
    return len(set(filled)) <= 1


def _merge_qty_equivalent_cluster(rows: List[EBOMItem], original_code: str) -> EBOMItem:
    rows = [_canonicalize_row(r) for r in rows]
    qs = [to_canonical(r.qty, r.unit)[0] for r in rows]
    units = {to_canonical(r.qty, r.unit)[1] for r in rows}
    unit = next(iter(units))
    merged_qty = sum(qs) / len(qs)
    desc = max((r.description for r in rows), key=len)
    cats = [(r.category or "").strip() for r in rows if (r.category or "").strip()]
    cat = cats[0] if cats else ""
    parent_out = rows[0].parent
    if _norm_parent(rows[0].parent) == "FINAL":
        parent_out = None
    sources = [_snapshot(r) for r in rows]
    return EBOMItem(
        item_code=original_code,
        description=desc,
        qty=merged_qty,
        unit=unit,
        category=cat,
        parent=parent_out,
        merge_source_items=sources,
        resolution_confidence=1.0,
        merge_type="deduplicated",
        original_item_code=original_code,
        resolution_applied=True,
    )


def collapse_quantity_equivalence(
    original_code: str,
    rows: List[EBOMItem],
) -> Tuple[List[EBOMItem], List[Dict[str, Any]]]:
    """Cluster using raw units so m/mm/km edges are visible; merge emits canonical qty/unit."""
    meta: List[Dict[str, Any]] = []
    out: List[EBOMItem] = []

    by_parent: Dict[str, List[EBOMItem]] = defaultdict(list)
    for r in rows:
        by_parent[_norm_parent(r.parent)].append(r)

    for pk, pbucket in sorted(by_parent.items(), key=lambda x: x[0]):
        by_dim: Dict[str, List[EBOMItem]] = defaultdict(list)
        for r in pbucket:
            _, _, dim = to_canonical(r.qty, r.unit)
            by_dim[dim].append(r)
        for dim, dbucket in sorted(by_dim.items(), key=lambda x: x[0]):
            clusters = _cluster_qty_equivalent(dbucket)
            for cl in clusters:
                if len(cl) == 1:
                    out.append(_canonicalize_row(cl[0]))
                    continue
                if not _categories_ok_for_collapse(cl):
                    out.extend(cl)
                    continue
                merged = _merge_qty_equivalent_cluster(cl, original_code)
                out.append(merged)
                meta.append(
                    {
                        "item_code": original_code,
                        "parent": pk,
                        "dimension": dim,
                        "collapsed_from": len(cl),
                    }
                )
    return out, meta


def _aggregated_similarity(descriptions: List[str]) -> bool:
    if len(descriptions) < 2:
        return True
    sims: List[float] = []
    for i in range(len(descriptions)):
        for j in range(i + 1, len(descriptions)):
            sims.append(description_similarity(descriptions[i], descriptions[j]))
    if not sims:
        return True
    avg = sum(sims) / len(sims)
    mx = max(sims)
    return avg >= _SIM_AVG_MIN and mx >= _SIM_MAX_MIN


def _merge_rows_same_spec(
    rows: List[EBOMItem],
    final_code: str,
    original_code: str,
) -> Optional[EBOMItem]:
    acc = rows[0]
    combined_mt: Optional[str] = None
    for nxt in rows[1:]:
        if _norm_parent(acc.parent) != _norm_parent(nxt.parent):
            return None
        cat, cat_bad = _merge_categories(acc.category, nxt.category)
        if cat_bad:
            return None
        qa, ua, da = to_canonical(acc.qty, acc.unit)
        qb, ub, db = to_canonical(nxt.qty, nxt.unit)
        if ua != ub or not _dimensions_compatible(da, db):
            return None
        q_out, step = _qty_merge_decision(qa, qb)
        if q_out is None:
            return None
        desc = _pick_description(acc.description, nxt.description)
        parent_out = acc.parent if acc.parent else nxt.parent
        if _norm_parent(acc.parent) == "FINAL":
            parent_out = None
        if getattr(acc, "merge_source_items", None):
            sources = list(acc.merge_source_items) + [_snapshot(nxt)]
        else:
            sources = [_snapshot(acc), _snapshot(nxt)]
        if combined_mt is None:
            combined_mt = step
        elif step == "summed" or combined_mt == "summed":
            combined_mt = "summed"
        otags = _merge_original_tags_pair(acc, nxt)
        acc = EBOMItem(
            item_code=final_code,
            description=desc,
            qty=q_out,
            unit=ua,
            category=cat or "",
            parent=parent_out,
            merge_source_items=sources,
            resolution_confidence=1.0,
            merge_type=combined_mt or step,
            original_item_code=original_code,
            resolution_applied=True,
            original_type_tags=otags,
        )
    acc = replace(acc, item_code=final_code, original_item_code=original_code, resolution_applied=True)
    return acc


def _try_merge_no_spec(rows: List[EBOMItem], final_code: str, original_code: str) -> Optional[EBOMItem]:
    if not _aggregated_similarity([r.description for r in rows]):
        return None
    return _merge_rows_same_spec(rows, final_code, original_code)


def _quarantine_group(
    base_code: str,
    rows: List[EBOMItem],
    reason: str,
    severity: str = "HIGH",
) -> Tuple[List[EBOMItem], Dict[str, Any]]:
    meta = {
        "item_code": base_code,
        "status": "quarantined",
        "reason": reason,
        "severity": severity,
        "final_items": [_item_to_dict(r) for r in rows],
    }
    return [], meta


def _resolve_unit_and_merge(
    code: str,
    bucket: List[EBOMItem],
    fp: Tuple[Any, ...],
    original_code: str,
) -> Tuple[List[EBOMItem], Dict[str, Any]]:
    """Same fingerprint + same parent: unit split or merge."""
    by_dim: Dict[str, List[EBOMItem]] = defaultdict(list)
    for r in bucket:
        _, _, dim = to_canonical(r.qty, r.unit)
        by_dim[dim].append(r)

    if len(by_dim) > 1:
        out: List[EBOMItem] = []
        for dim, sub in by_dim.items():
            for r in sub:
                uslug = _slug(_unit_base(r.unit), 12)
                new_c = f"{code}__U_{uslug}"
                out.append(
                    replace(
                        _canonicalize_row(r),
                        item_code=new_c,
                        original_item_code=original_code,
                        resolution_applied=True,
                    )
                )
        return out, {
            "item_code": original_code,
            "status": "split",
            "reason": "unit",
            "final_items": [_item_to_dict(x) for x in out],
        }

    sub = bucket
    sub = [_canonicalize_row(r) for r in sub]
    if len(sub) == 1:
        one = replace(
            sub[0],
            item_code=code,
            original_item_code=original_code,
            resolution_applied=True,
        )
        return [one], {
            "item_code": original_code,
            "status": "merged",
            "reason": "merged",
            "final_items": [_item_to_dict(one)],
        }

    if _is_no_spec(fp):
        merged = _try_merge_no_spec(sub, code, original_code)
        if merged is None:
            return _quarantine_group(original_code, sub, "ambiguous")
        return [merged], {
            "item_code": original_code,
            "status": "merged",
            "reason": "merged",
            "final_items": [_item_to_dict(merged)],
        }

    merged = _merge_rows_same_spec(sub, code, original_code)
    if merged is None:
        return _quarantine_group(original_code, sub, "ambiguous")
    return [merged], {
        "item_code": original_code,
        "status": "merged",
        "reason": "merged",
        "final_items": [_item_to_dict(merged)],
    }


def _resolve_uniform_fp_group(
    code: str,
    rows: List[EBOMItem],
    fp: Tuple[Any, ...],
    original_code: str,
) -> Tuple[List[EBOMItem], Dict[str, Any]]:
    rows = [_canonicalize_row(r) for r in rows]
    by_parent: Dict[str, List[EBOMItem]] = defaultdict(list)
    for r in rows:
        pk = _norm_parent(r.parent)
        by_parent[pk].append(r)

    if len(by_parent) == 1:
        pk = next(iter(by_parent.keys()))
        bucket = by_parent[pk]
        return _resolve_unit_and_merge(code, bucket, fp, original_code)

    if _is_no_spec(fp) and not _aggregated_similarity([r.description for r in rows]):
        return _quarantine_group(original_code, rows, "ambiguous")

    out_all: List[EBOMItem] = []
    metas: List[Dict[str, Any]] = []
    for pk, bucket in sorted(by_parent.items(), key=lambda x: x[0]):
        pslug = _slug(pk)
        new_code = f"{code}__P_{pslug}"
        part, meta = _resolve_unit_and_merge(new_code, bucket, fp, original_code)
        if meta.get("status") == "quarantined":
            return part, meta
        out_all.extend(part)
        metas.append(meta)

    sub_reason = "parent"
    if any(m.get("reason") == "unit" for m in metas):
        sub_reason = "unit"
    agg = {
        "item_code": original_code,
        "status": "split",
        "reason": sub_reason,
        "final_items": [_item_to_dict(x) for x in out_all],
    }
    return out_all, agg


def _deterministic_resolve_group(original_code: str, rows: List[EBOMItem]) -> Tuple[List[EBOMItem], Dict[str, Any]]:
    rows = [_canonicalize_row(r) for r in rows]
    sigs = [extract_spec_signature(r.description) for r in rows]
    fps = [_fingerprint(s) for s in sigs]
    unique = list(dict.fromkeys(fps))

    if len(unique) == 1:
        fp = unique[0]
        return _resolve_uniform_fp_group(original_code, rows, fp, original_code)

    slugs: Dict[str, Tuple[Any, ...]] = {}
    for fp in unique:
        s = _fp_slug(fp)
        if s in slugs and slugs[s] != fp:
            return _quarantine_group(original_code, rows, "ambiguous")
        slugs[s] = fp

    out_all: List[EBOMItem] = []
    final_items: List[Dict[str, Any]] = []
    for fp in sorted(unique, key=lambda x: str(x)):
        part = [r for r, f in zip(rows, fps) if f == fp]
        slug = _fp_slug(fp)
        sub_code = f"{original_code}__{slug}"
        part_out, sub_meta = _resolve_uniform_fp_group(sub_code, part, fp, original_code)
        if sub_meta.get("status") == "quarantined":
            return part_out, sub_meta
        out_all.extend(part_out)
        final_items.extend(sub_meta.get("final_items", []))

    return out_all, {
        "item_code": original_code,
        "status": "split",
        "reason": "spec",
        "final_items": final_items,
    }


def prevalidate_items(items: List[EBOMItem]) -> Tuple[List[EBOMItem], Dict[str, Any]]:
    """
    Pre-validation: reject missing item_code; invalid unit.
    qty <= 0 is handled by quantity_safety_check_items (entire item_code) before normalize.
    """
    ok: List[EBOMItem] = []
    rejected: List[Dict[str, Any]] = []
    quarantined: List[Dict[str, Any]] = []
    for it in items:
        code = (it.item_code or "").strip()
        if not code:
            rejected.append(
                {
                    "item_code": "",
                    "description": it.description,
                    "reason": "missing item_code",
                }
            )
            continue
        _, _, dim = to_canonical(it.qty, it.unit)
        ub = _unit_base(it.unit)
        if dim == "unknown" and ub not in ("",):
            quarantined.append(
                {
                    "item_code": code,
                    "description": it.description,
                    "reason": "invalid_unit",
                    "severity": "HIGH",
                }
            )
            continue
        ok.append(it)
    return ok, {"rejected": rejected, "quarantined": quarantined}


def resolve_conflicts(
    items: List[EBOMItem],
    normalization_report: Dict[str, Any],
) -> Tuple[List[EBOMItem], Dict[str, Any]]:
    del normalization_report

    by_code: Dict[str, List[EBOMItem]] = defaultdict(list)
    for it in items:
        c = it.item_code.strip()
        if c:
            by_code[c].append(it)

    out: List[EBOMItem] = []
    groups_meta: List[Dict[str, Any]] = []
    quarantined: List[Dict[str, Any]] = []
    collapse_log: List[Dict[str, Any]] = []

    for code in sorted(by_code.keys()):
        rows = by_code[code]
        if len(rows) == 1:
            out.append(_canonicalize_row(rows[0]))
            continue
        collapsed, cmeta = collapse_quantity_equivalence(code, rows)
        collapse_log.extend(cmeta)
        if len(collapsed) == 1:
            one = replace(
                collapsed[0],
                item_code=code,
                original_item_code=collapsed[0].original_item_code or code,
            )
            out.append(one)
            groups_meta.append(
                {
                    "item_code": code,
                    "status": "merged",
                    "reason": "merged",
                    "final_items": [_item_to_dict(one)],
                    "quantity_collapse": bool(cmeta),
                }
            )
            continue
        resolved, meta = _deterministic_resolve_group(code, collapsed)
        if meta.get("status") == "quarantined":
            quarantined.append(meta)
        else:
            if cmeta:
                meta = {**meta, "quantity_collapse": True}
            groups_meta.append(meta)
            out.extend(resolved)

    block_erp = any(q.get("severity") == "HIGH" for q in quarantined)
    return out, {
        "groups": groups_meta,
        "quarantined": quarantined,
        "resolved": groups_meta,
        "unresolved": [],
        "block_erp": block_erp,
        "quantity_equivalence_collapses": collapse_log,
    }
