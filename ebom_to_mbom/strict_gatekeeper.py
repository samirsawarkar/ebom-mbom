"""
Strict EBOM gatekeeper: normalize (non-structural) + validate + strict output contract.
No auto-fixes, no merge resolution. BLOCK stops pipeline; REVIEW is reported only.
Deterministic: integer Jaccard thresholds only, stable sorts, strict spec tokens only.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Set, Tuple

from .models import EBOMItem
from .normalization import _unit_base, to_canonical

_ROOT_PARENT = "FINAL"
_DATASET = "_dataset"

# Jaccard ≥ 35%: inter * 100 >= union * 35 (REVIEW)
_JACCARD_35_NUM = 35
_JACCARD_35_DEN = 100
# Strictly below 20%: inter * 100 < union * 20 (BLOCK only below this)
_JACCARD_20_NUM = 20
_JACCARD_20_DEN = 100

_IDENTITY_STOP_WORDS: frozenset[str] = frozenset({"and", "with", "of"})

# Industrial parent placeholder: hyphen-separated segments (e.g. SA-100, PRD-CTRL-01, RM-001).
# Matches real EBOM partial imports where parent row may be absent; not garbage strings.
_VALID_PARENT_CODE_PATTERN = re.compile(
    r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\Z",
    re.ASCII,
)

_KNOWN_UNIT_DOMAINS: Dict[str, str] = {
    "pcs": "count",
    "unit": "count",
    "m": "length",
    "mm": "length",
    "kg": "mass",
    "g": "mass",
    "L": "volume",
    "ml": "volume",
}


def _parent_looks_like_valid_item_code(p: str) -> bool:
    s = str(p).strip().upper()
    if not s or s == _ROOT_PARENT:
        return False
    return bool(_VALID_PARENT_CODE_PATTERN.match(s))


def _unit_alias_to_canonical_input(raw: str) -> str:
    """Lowercase/strip + aliases before to_canonical."""
    if re.search(r"(?<![a-z])(?:tons?|tonnes?)(?![a-z])", (raw or "").lower()):
        return "tonne"
    u = _unit_base(raw)
    if u in ("ltr", "litre", "litres", "liter", "liters"):
        return "L"
    if u == "gm":
        return "g"
    if u in ("nos", "no"):
        return "nos"
    if u in ("t", "mt", "ton", "tonne", "tonnes", "tons", "metricton"):
        return "tonne"
    if u.endswith("s") and len(u) > 1:
        stem = u[:-1]
        if stem == "piece":
            return "piece"
    return (raw or "").strip() or "pcs"


def _parent_norm(p: Any) -> str:
    if p is None:
        return _ROOT_PARENT
    s = str(p).strip()
    if not s or s.upper() == _ROOT_PARENT:
        return _ROOT_PARENT
    return s


def _parent_key_cross_detect(p: Any) -> str:
    if p is None:
        return _ROOT_PARENT
    s = str(p).strip()
    if not s or s.upper() == _ROOT_PARENT:
        return _ROOT_PARENT
    return s.upper()


def _unit_recognized_by_canonical(unit: str) -> bool:
    u_in = _unit_alias_to_canonical_input(unit)
    try:
        _, _, dim = to_canonical(1.0, u_in)
        return dim != "unknown"
    except Exception:
        return False


def _row_domain_tag(it: EBOMItem) -> str:
    u_in = _unit_alias_to_canonical_input(it.unit)
    try:
        _, _, dim = to_canonical(float(it.qty), u_in)
    except Exception:
        dim = "unknown"
    if dim == "count":
        return "count"
    if dim == "length_m":
        return "length"
    if dim == "mass_kg":
        return "mass"
    if dim == "volume_L":
        return "volume"
    ub = _unit_base(it.unit)
    if ub in _KNOWN_UNIT_DOMAINS:
        return _KNOWN_UNIT_DOMAINS[ub]
    return "unknown"


def normalize_items_strict(items: List[EBOMItem]) -> Tuple[List[EBOMItem], Dict[str, Any]]:
    out: List[EBOMItem] = []
    changed = 0
    unknown_units = 0
    for it in items:
        base = _unit_base(it.unit)
        u_in = _unit_alias_to_canonical_input(it.unit)
        try:
            q, u, dim = to_canonical(float(it.qty), u_in)
            if dim == "unknown":
                unknown_units += 1
                out.append(it)
                continue
            nxt = replace(it, qty=q, unit=u)
            out.append(nxt)
            if abs(float(it.qty) - float(q)) > 1e-12 or str(it.unit) != str(u):
                changed += 1
        except Exception:
            unknown_units += 1
            out.append(it)
        if base == "":
            unknown_units += 0
    return out, {
        "stage": "strict_normalize",
        "input_rows": len(items),
        "output_rows": len(out),
        "rows_changed": changed,
        "unknown_units_seen": unknown_units,
    }


def _issue_key(item_code: str, issue_type: str, reason: str) -> Tuple[str, str, str]:
    return (item_code, issue_type, reason)


def _add_blocking(
    blocking: List[Dict[str, str]],
    seen_b: Set[Tuple[str, str, str]],
    item_code: str,
    issue_type: str,
    reason: str,
) -> None:
    key = _issue_key(item_code, issue_type, reason)
    if key in seen_b:
        return
    seen_b.add(key)
    blocking.append({"item_code": item_code, "issue_type": issue_type, "reason": reason})


def _add_review(
    review: List[Dict[str, str]],
    seen_r: Set[Tuple[str, str, str]],
    item_code: str,
    issue_type: str,
    reason: str,
) -> None:
    key = _issue_key(item_code, issue_type, reason)
    if key in seen_r:
        return
    seen_r.add(key)
    review.append({"item_code": item_code, "issue_type": issue_type, "reason": reason})


def _norm_desc_tokens(description: str) -> frozenset[str]:
    s = (description or "").lower()
    s = re.sub(r"[^\w\s]", " ", s)
    raw_tokens = re.findall(r"[a-z0-9]+", s)
    out: Set[str] = set()
    for t in raw_tokens:
        if t and t not in _IDENTITY_STOP_WORDS:
            out.add(t)
    return frozenset(out)


def _pair_jaccard_ge(a: frozenset[str], b: frozenset[str], num: int, den: int) -> bool:
    if not a and not b:
        return True
    inter = len(a & b)
    union = len(a | b)
    if union == 0:
        return True
    return inter * den >= union * num


def _pair_jaccard_strict_lt(a: frozenset[str], b: frozenset[str], num: int, den: int) -> bool:
    if not a and not b:
        return False
    inter = len(a & b)
    union = len(a | b)
    if union == 0:
        return False
    return inter * den < union * num


def _all_pairs_jaccard_ge_threshold(descs: List[str], num: int, den: int) -> bool:
    if len(descs) < 2:
        return True
    tokens = [_norm_desc_tokens(d) for d in descs]
    for i in range(len(tokens)):
        for j in range(i + 1, len(tokens)):
            if not _pair_jaccard_ge(tokens[i], tokens[j], num, den):
                return False
    return True


def _any_pair_jaccard_strict_below_threshold(descs: List[str], num: int, den: int) -> bool:
    if len(descs) < 2:
        return False
    tokens = [_norm_desc_tokens(d) for d in descs]
    for i in range(len(tokens)):
        for j in range(i + 1, len(tokens)):
            if _pair_jaccard_strict_lt(tokens[i], tokens[j], num, den):
                return True
    return False


def _absolute_final_force_review(
    domain_tags: Set[str],
    row_fps: List[frozenset[str]],
    desc_list: List[str],
    missing_parent: Optional[str],
) -> bool:
    """
    Same single domain and (valid parent code pattern OR spec match OR ≥35% Jaccard).
    """
    non_unk = {d for d in domain_tags if d != "unknown"}
    if len(non_unk) > 1:
        return False
    if missing_parent and _parent_looks_like_valid_item_code(missing_parent):
        return True
    if len(desc_list) >= 2 and len(set(row_fps)) <= 1:
        return True
    if len(desc_list) >= 2 and _all_pairs_jaccard_ge_threshold(
        desc_list, _JACCARD_35_NUM, _JACCARD_35_DEN
    ):
        return True
    return False


def _emit_identity_or_spec_block(
    blocking: List[Dict[str, str]],
    review: List[Dict[str, str]],
    seen_b: Set[Tuple[str, str, str]],
    seen_r: Set[Tuple[str, str, str]],
    code: str,
    issue_type: str,
    block_reason: str,
    review_reason: str,
    force_block: bool,
    domain_tags: Set[str],
    row_fps: List[frozenset[str]],
    desc_list: List[str],
) -> None:
    if (
        not force_block
        and issue_type in ("identity_conflict", "spec_conflict")
        and _absolute_final_force_review(domain_tags, row_fps, desc_list, None)
    ):
        _add_review(review, seen_r, code, issue_type, review_reason)
        return
    _add_blocking(blocking, seen_b, code, issue_type, block_reason)


def _emit_invalid_parent(
    blocking: List[Dict[str, str]],
    review: List[Dict[str, str]],
    seen_b: Set[Tuple[str, str, str]],
    seen_r: Set[Tuple[str, str, str]],
    code: str,
    p: str,
    domain_tags: Set[str],
    row_fps: List[frozenset[str]],
    desc_list: List[str],
) -> None:
    reason = f"parent {p!r} not found in dataset"
    if _parent_looks_like_valid_item_code(p):
        _add_review(
            review,
            seen_r,
            code,
            "invalid_parent",
            reason + " (parent matches industrial code pattern; verify BOM)",
        )
    elif _absolute_final_force_review(domain_tags, row_fps, desc_list, p):
        _add_review(review, seen_r, code, "invalid_parent", reason + " (review)")
    else:
        _add_blocking(blocking, seen_b, code, "invalid_parent", reason)


def _canonical_numeric_token(num_str: str) -> str:
    try:
        d = Decimal(num_str)
    except InvalidOperation:
        return num_str.strip().lower()
    s = format(d.normalize(), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.lower()


def _strict_spec_fingerprint(description: str) -> frozenset[str]:
    raw = (description or "").strip()
    if not raw:
        return frozenset()
    dlower = raw.lower()
    parts: List[str] = []

    for m in re.finditer(r"(?i)\bM\s*(\d+)\b", raw):
        parts.append(f"m:{m.group(1)}")

    for m in re.finditer(r"(?i)(\d+(?:\.\d+)?)\s*mm\b", raw):
        parts.append(f"mm:{_canonical_numeric_token(m.group(1))}")

    for m in re.finditer(r"(?i)\b(\d+(?:\.\d+)?)\s*A\b", raw):
        parts.append(f"a:{_canonical_numeric_token(m.group(1))}")

    for m in re.finditer(r"(?i)\b(\d+)\s*I\s*/\s*O\b", raw):
        parts.append(f"io:{m.group(1)}")
    for m in re.finditer(r"(?i)\b(\d+)\s*I/O\b", raw):
        parts.append(f"io:{m.group(1)}")
    for m in re.finditer(r"(?i)(?<![a-z0-9])(\d+)\s*IO\b", raw):
        parts.append(f"io:{m.group(1)}")

    if re.search(r"(?<![a-z0-9])oil(?![a-z0-9])", dlower):
        parts.append("kw:oil")
    if re.search(r"(?<![a-z0-9])grease(?![a-z0-9])", dlower):
        parts.append("kw:grease")

    return frozenset(parts)


def validate_ebom_strict(items: List[EBOMItem]) -> Dict[str, Any]:
    blocking: List[Dict[str, str]] = []
    review: List[Dict[str, str]] = []
    seen_b: Set[Tuple[str, str, str]] = set()
    seen_r: Set[Tuple[str, str, str]] = set()

    total = len(items)
    by_code: Dict[str, List[EBOMItem]] = defaultdict(list)
    children_by_parent: Dict[str, Set[str]] = defaultdict(set)
    codes: Set[str] = set()

    for pos, it in enumerate(items, start=1):
        code = (it.item_code or "").strip()
        if not code:
            desc = (it.description or "").strip()
            preview = (desc[:72] + "…") if len(desc) > 72 else desc
            reason = f"item_code is mandatory (BOM position {pos}"
            if preview:
                reason += f", description {preview!r}"
            reason += ")"
            _add_blocking(
                blocking,
                seen_b,
                "",
                "missing_item_code",
                reason,
            )
            continue
        codes.add(code)
        by_code[code].append(it)

        p = _parent_norm(it.parent)
        if p != _ROOT_PARENT:
            children_by_parent[p].add(code)

        if float(it.qty) <= 0:
            _add_blocking(
                blocking,
                seen_b,
                code,
                "invalid_quantity",
                f"qty must be > 0 (got {it.qty})",
            )

        if not _unit_recognized_by_canonical(it.unit):
            _add_blocking(
                blocking,
                seen_b,
                code,
                "unknown_unit",
                f"unknown unit {it.unit!r}; cannot map to count/length/mass/volume",
            )

    roots = [it for it in items if (it.item_code or "").strip() and _parent_norm(it.parent) == _ROOT_PARENT]
    root_codes = sorted({(it.item_code or "").strip() for it in roots})
    if len(root_codes) != 1:
        _add_blocking(
            blocking,
            seen_b,
            _DATASET,
            "invalid_root_structure",
            f"expected exactly one root product, found {len(root_codes)}",
        )

    root_code = root_codes[0] if len(root_codes) == 1 else None

    for code, group in by_code.items():
        parents = {_parent_key_cross_detect(x.parent) for x in group}
        if len(parents) > 1:
            _add_review(
                review,
                seen_r,
                code,
                "cross_parent_conflict",
                f"same item_code appears under multiple parents: {sorted(parents)}",
            )

        domain_tags: Set[str] = set()
        for x in group:
            domain_tags.add(_row_domain_tag(x))

        desc_norm_lower = {(x.description or "").strip().lower() for x in group}
        desc_list = [(x.description or "").strip() for x in group]
        row_fps = [_strict_spec_fingerprint(d) for d in desc_list]
        sigs_set = set(row_fps)
        non_unknown_domains = {d for d in domain_tags if d != "unknown"}
        cross_domain = len(non_unknown_domains) > 1

        # 1) Spec conflict (before identity)
        if len(sigs_set) > 1:
            if cross_domain:
                _add_blocking(
                    blocking,
                    seen_b,
                    code,
                    "spec_conflict",
                    "same item_code has conflicting specifications across mixed unit domains",
                )
            elif _all_pairs_jaccard_ge_threshold(desc_list, _JACCARD_35_NUM, _JACCARD_35_DEN):
                _add_review(
                    review,
                    seen_r,
                    code,
                    "spec_conflict",
                    "same item_code has conflicting specifications (high description similarity)",
                )
            elif any(len(f) == 0 for f in row_fps):
                _add_review(
                    review,
                    seen_r,
                    code,
                    "spec_conflict",
                    "same item_code has conflicting specifications (partial specification extraction)",
                )
            elif not _any_pair_jaccard_strict_below_threshold(
                desc_list, _JACCARD_20_NUM, _JACCARD_20_DEN
            ):
                _add_review(
                    review,
                    seen_r,
                    code,
                    "spec_conflict",
                    "same item_code has conflicting specifications (moderate description similarity)",
                )
            else:
                _emit_identity_or_spec_block(
                    blocking,
                    review,
                    seen_b,
                    seen_r,
                    code,
                    "spec_conflict",
                    "same item_code has conflicting specifications (low description similarity)",
                    "same item_code has conflicting specifications (review)",
                    force_block=False,
                    domain_tags=domain_tags,
                    row_fps=row_fps,
                    desc_list=desc_list,
                )

        if "unknown" in domain_tags:
            _add_blocking(
                blocking,
                seen_b,
                code,
                "unknown_unit",
                "unknown unit prevents deterministic domain validation",
            )
        if len(non_unknown_domains) > 1:
            _add_blocking(
                blocking,
                seen_b,
                code,
                "unit_conflict",
                f"same item_code mixes unit domains: {sorted(domain_tags)}",
            )

        # 3) Identity (spec match → never BLOCK; 20–35% band → REVIEW; BLOCK only if <20%)
        if len(desc_norm_lower) > 1:
            if len(sigs_set) <= 1:
                _add_review(
                    review,
                    seen_r,
                    code,
                    "identity_conflict",
                    "same item_code has different descriptions (matching specification)",
                )
            elif _all_pairs_jaccard_ge_threshold(desc_list, _JACCARD_35_NUM, _JACCARD_35_DEN):
                _add_review(
                    review,
                    seen_r,
                    code,
                    "identity_conflict",
                    "same item_code has different descriptions (high text similarity)",
                )
            elif _any_pair_jaccard_strict_below_threshold(
                desc_list, _JACCARD_20_NUM, _JACCARD_20_DEN
            ):
                _emit_identity_or_spec_block(
                    blocking,
                    review,
                    seen_b,
                    seen_r,
                    code,
                    "identity_conflict",
                    "same item_code has different descriptions",
                    "same item_code has different descriptions (review)",
                    force_block=False,
                    domain_tags=domain_tags,
                    row_fps=row_fps,
                    desc_list=desc_list,
                )
            else:
                _add_review(
                    review,
                    seen_r,
                    code,
                    "identity_conflict",
                    "same item_code has different descriptions (moderate text similarity)",
                )

        for x in group:
            p = _parent_norm(x.parent)
            if p != _ROOT_PARENT and p not in codes:
                _emit_invalid_parent(
                    blocking,
                    review,
                    seen_b,
                    seen_r,
                    code,
                    p,
                    domain_tags,
                    row_fps,
                    desc_list,
                )

    if root_code:
        for code in sorted(codes):
            if code == root_code:
                continue
            grp = by_code.get(code) or []
            if not grp:
                continue
            path: Set[str] = set()
            hops = 0
            parent = _parent_norm(grp[0].parent)
            g_domain = {_row_domain_tag(x) for x in grp}
            g_desc = [(x.description or "").strip() for x in grp]
            g_fps = [_strict_spec_fingerprint(d) for d in g_desc]
            while parent != _ROOT_PARENT:
                hops += 1
                if hops > max(len(codes) + 2, 8):
                    _add_blocking(
                        blocking,
                        seen_b,
                        code,
                        "hierarchy_conflict",
                        "circular parent chain detected",
                    )
                    break
                if parent in path or parent == code:
                    _add_blocking(
                        blocking,
                        seen_b,
                        code,
                        "hierarchy_conflict",
                        "circular parent chain detected",
                    )
                    break
                path.add(parent)
                pgrp = by_code.get(parent) or []
                if not pgrp:
                    _emit_invalid_parent(
                        blocking,
                        review,
                        seen_b,
                        seen_r,
                        code,
                        parent,
                        g_domain,
                        g_fps,
                        g_desc,
                    )
                    break
                parent = _parent_norm(pgrp[0].parent)
            else:
                if path and root_code not in path:
                    _add_blocking(
                        blocking,
                        seen_b,
                        code,
                        "invalid_root_structure",
                        "item does not trace to the single root product",
                    )

        # Direct children of the root with no BOM children are common (paint, fans, buy parts).
        # Odoo push groups lines by classification assemblies, not raw EBOM parent; do not ERP-block.
        direct_children = sorted(children_by_parent.get(root_code, set()))
        for child in direct_children:
            if not children_by_parent.get(child):
                _add_review(
                    review,
                    seen_r,
                    child,
                    "invalid_hierarchy_attachment",
                    "component attaches directly to root — verify routing; re-parent under a sub-assembly if shop floor requires it",
                )

    status = "BLOCKED" if blocking else "PASS"
    blocking_sorted = sorted(blocking, key=lambda x: (x["item_code"], x["issue_type"], x["reason"]))
    review_sorted = sorted(review, key=lambda x: (x["item_code"], x["issue_type"], x["reason"]))
    summary = {
        "total_items": total,
        "blocking_count": len(blocking_sorted),
        "review_count": len(review_sorted),
    }
    return {
        "status": status,
        "blocking_issues": blocking_sorted,
        "review_issues": review_sorted,
        "summary": summary,
        "block_erp": status == "BLOCKED",
    }
