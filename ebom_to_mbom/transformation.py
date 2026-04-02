"""
ebom_to_mbom/transformation.py
Phase 2–4: tag phantom / consumable, then collapse phantom rows (reparent children, drop phantom).
Operates after classification, before MBOM generation.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

from .config import load_rules
from .models import ClassifiedItem


def _keyword_lists(rules: Dict) -> tuple[list[str], list[str]]:
    """Read transformations.*_keywords; safe defaults if section missing."""
    block = rules.get("transformations")
    if not isinstance(block, dict):
        block = {}
    ph = block.get("phantom_keywords") or []
    co = block.get("consumable_keywords") or []
    phantom = [str(k).lower() for k in ph if str(k).strip()]
    consumable = sorted(
        (str(k).lower() for k in co if str(k).strip()),
        key=len,
        reverse=True,
    )
    return phantom, consumable


def _consumable_kw_matches(desc_lower: str, kw: str) -> bool:
    """Substring for phrases; word-boundary for short tokens that would false-positive inside other words."""
    k = kw.strip().lower()
    if not k:
        return False
    if " " in k:
        return k in desc_lower
    if k in ("tie", "wrap"):
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", desc_lower))
    return k in desc_lower


def _matches_any(desc_lower: str, keywords: list[str]) -> bool:
    return any(_consumable_kw_matches(desc_lower, k) for k in keywords)


def _norm_parent(p: Optional[str]) -> str:
    """Top-level anchor: empty / None / FINAL → 'FINAL'."""
    if p is None:
        return "FINAL"
    s = str(p).strip()
    if not s or s.upper() == "FINAL":
        return "FINAL"
    return s


def _item_lookup(items: List[ClassifiedItem]) -> Dict[str, ClassifiedItem]:
    """item_code → row (last duplicate wins — avoid duplicate codes in source when possible)."""
    m: Dict[str, ClassifiedItem] = {}
    for ci in items:
        code = ci.item_code.strip()
        if code:
            m[code] = ci
    return m


def _phantom_depth(ci: ClassifiedItem, lookup: Dict[str, ClassifiedItem]) -> int:
    """Distance up the EBOM parent chain until FINAL / missing parent row (deepest first for collapse)."""
    depth = 0
    cur: Optional[str] = ci.item.parent
    seen: set[str] = set()
    while cur is not None:
        s = str(cur).strip()
        if not s or s.upper() == "FINAL":
            break
        if s in seen:
            break
        seen.add(s)
        depth += 1
        parent_row = lookup.get(s)
        if parent_row is None:
            break
        cur = parent_row.item.parent
    return depth


def _collapse_phantoms(items: List[ClassifiedItem]) -> None:
    """
    Remove phantom rows; direct EBOM children get phantom's parent (or FINAL).
    Nested phantoms: collapse deepest first. Loop-safe cap on iterations.
    """
    max_passes = max(len(items) + 2, 8)
    for _ in range(max_passes):
        phantoms = [ci for ci in items if ci.is_phantom]
        if not phantoms:
            break
        lookup = _item_lookup(items)
        phantoms.sort(key=lambda c: _phantom_depth(c, lookup), reverse=True)
        ph = phantoms[0]
        pcode = ph.item_code.strip()
        new_parent = _norm_parent(ph.item.parent)

        for c in items:
            if c is ph:
                continue
            cp = c.item.parent
            if cp is not None and str(cp).strip() == pcode:
                c.item.parent = new_parent
                c.transformation_applied.append("reparented_phantom_collapse")

        items[:] = [c for c in items if c is not ph]


def transform_items(
    classified_items: List[ClassifiedItem],
    rules: Optional[Dict] = None,
) -> List[ClassifiedItem]:
    """
    Tag phantom / consumable from rules.json, then collapse phantom assemblies using EBOM parent links.
    """
    r = rules if rules is not None else load_rules()
    phantom_kws, consumable_kws = _keyword_lists(r)

    for ci in classified_items:
        desc_lower = (ci.item.description or "").lower()
        base = ci.reason or ""
        extras: list[str] = []

        if consumable_kws and _matches_any(desc_lower, consumable_kws):
            ci.is_consumable = True
            extras.append("consumable detected")

        if phantom_kws and _matches_any(desc_lower, phantom_kws):
            ci.is_phantom = True
            extras.append("phantom detected")

        if extras:
            parts = ([base] if base else []) + extras
            ci.reason = " | ".join(parts)
        else:
            ci.reason = base

    _collapse_phantoms(classified_items)
    return classified_items
