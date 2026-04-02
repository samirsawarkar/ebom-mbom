"""
Pre-ERP sanity checks: quantities, parent references (non-industrial orphans), cycles.
Duplicate item_code under same parent is allowed (normal EBOM). Used before Odoo push.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Set, Tuple

from .models import ClassifiedItem, MBOMNode, MBOMTree

# Parent string looks like an industrial item code (partial BOM / missing row is normal).
_INDUSTRIAL_PARENT = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\Z", re.ASCII)


def _industrial_parent_placeholder(pk: str) -> bool:
    s = str(pk).strip().upper()
    return bool(s and _INDUSTRIAL_PARENT.match(s))


def _parent_norm(p: Any) -> str:
    if p is None:
        return "FINAL"
    s = str(p).strip()
    if not s or s.upper() == "FINAL":
        return "FINAL"
    return s


def validate_mbom_for_erp(
    mbom: MBOMTree,
    classified: List[ClassifiedItem],
) -> Tuple[bool, List[str], Dict[str, Any]]:
    """
    Returns (ok, error_messages, detail_dict).
    """
    errors: List[str] = []
    details: Dict[str, Any] = {
        "duplicate_under_parent": [],
        "bad_qty": [],
        "orphan_parent": [],
        "circular_parent": [],
    }

    codes: Set[str] = {ci.item_code.strip() for ci in classified}

    for ci in classified:
        ic = ci.item_code.strip()
        pk = _parent_norm(ci.item.parent)
        if pk != "FINAL" and pk not in codes and not _industrial_parent_placeholder(pk):
            msg = f"Orphan or missing parent row: item {ic!r} references parent {pk!r} not present in BOM"
            errors.append(msg)
            details["orphan_parent"].append({"item_code": ic, "parent": pk})
        if ci.item.qty <= 0:
            msg = f"Non-positive qty: {ic!r} qty={ci.item.qty}"
            errors.append(msg)
            details["bad_qty"].append({"item_code": ic, "qty": ci.item.qty})

    lookup: Dict[str, ClassifiedItem] = {}
    for ci in classified:
        lookup[ci.item_code.strip()] = ci

    for ci in classified:
        seen: Set[str] = set()
        cur: Any = ci.item.parent
        steps = 0
        while cur is not None and steps < len(classified) + 2:
            steps += 1
            s = str(cur).strip()
            if not s or s.upper() == "FINAL":
                break
            if s in seen:
                msg = f"Circular parent reference involving item_code {s!r}"
                errors.append(msg)
                details["circular_parent"].append({"item_code": ci.item_code.strip(), "cycle_at": s})
                break
            seen.add(s)
            nxt = lookup.get(s)
            if nxt is None:
                break
            cur = nxt.item.parent

    def walk_children(nodes: List[MBOMNode]) -> None:
        for n in nodes:
            walk_children(n.children)

    if mbom.hierarchy:
        walk_children(mbom.hierarchy)

    ok = len(errors) == 0
    return ok, errors, details
