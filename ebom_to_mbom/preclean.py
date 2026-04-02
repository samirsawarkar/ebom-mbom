"""
Deterministic pre-clean of raw EBOM rows before normalize / resolve / safety.
Rule-based only — no ML. Drops obvious garbage; fixes units and parents where safe.
"""
from __future__ import annotations

import difflib
import re
from collections import defaultdict
from dataclasses import replace
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .models import EBOMItem
from .normalization import _unit_base, to_canonical

_NOISE_DESC = ("unknown", "dummy", "test")
_CODE_PREFIX_RULES: Tuple[Tuple[str, bool], ...] = (
    ("PC-999", False),
    ("TEMP", True),
    ("XXX", True),
)

# Thread (M8) or explicit mm size — required to map "fastener" → bolt hint.
_FASTENER_BOLT_RE = re.compile(r"(?i)(?:\bm\s*\d+\b|\d+(?:\.\d+)?\s*mm\b)")

_SIM_THRESHOLD = 0.72


def _norm_parent_raw(p: Any) -> Optional[str]:
    if p is None:
        return None
    s = str(p).strip()
    if not s or s.upper() == "FINAL":
        return None
    return s


def _snapshot(it: EBOMItem) -> Dict[str, Any]:
    return {
        "item_code": it.item_code,
        "description": it.description,
        "qty": it.qty,
        "unit": it.unit,
        "parent": it.parent,
    }


def _is_noise_row(it: EBOMItem) -> bool:
    d = (it.description or "").lower()
    if "unknown" in d or "dummy" in d:
        return True
    if re.search(r"\btest\b", d):
        return True
    code = (it.item_code or "").strip().upper()
    for pref, ci in _CODE_PREFIX_RULES:
        c = pref.upper() if ci else pref
        if code.startswith(c):
            return True
    return False


def _normalize_units(it: EBOMItem) -> EBOMItem:
    ub = _unit_base(it.unit)
    if ub in ("g", "mm", "ml"):
        q, u, _dim = to_canonical(float(it.qty), it.unit)
        return replace(it, qty=q, unit=u)
    return it


def _remap_parent(bad: str, valid_codes: Set[str]) -> str:
    """Return mapped parent code or UNASSIGNED."""
    if bad.upper() == "FINAL":
        return "UNASSIGNED"
    best: Optional[str] = None
    best_r = 0.0
    bl = bad.lower()
    for c in sorted(valid_codes):
        r = difflib.SequenceMatcher(None, bl, c.lower()).ratio()
        if r > best_r or (r == best_r and best is not None and c < best):
            best_r = r
            best = c
    if best is not None and best_r >= _SIM_THRESHOLD:
        return best
    for c in sorted(valid_codes, key=lambda x: (-len(x), x)):
        if bad.startswith(c) or c.startswith(bad):
            return c
    return "UNASSIGNED"


def _wire_blocked(d: str) -> bool:
    return any(x in d for x in ("connector", "harness", "assembly"))


def _preclean_extra_tags_from_description(desc: str) -> Optional[Tuple[str, ...]]:
    """Positive hints only; no bolt from bare 'fastener' without thread/size."""
    raw = desc or ""
    d = raw.lower()
    if "grease" in d:
        return ("grease",)
    if re.search(r"\boil\b", d):
        return ("oil",)
    if "bolt" in d:
        return ("bolt",)
    if "nut" in d:
        return ("nut",)
    if not _wire_blocked(d):
        if "copper wire" in d or "copper wiring" in d:
            return ("wire",)
        if "pvc cable" in d:
            return ("wire",)
        if "electrical wire" in d:
            return ("wire",)
    if "fastener" in d and _FASTENER_BOLT_RE.search(raw):
        return ("bolt",)
    return None


_DESC_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+")
_SPEC_OR_NUM_RE = re.compile(
    r"(?i)(?:\d|m\s*\d+|\d+\s*mm\b|\d+\s*a\b|\d+\s*kw\b|\d+\s*(?:i/o|io)\b|mm2|mm²)"
)


def _desc_token_count(desc: str) -> int:
    return len(_DESC_TOKEN_RE.findall(desc or ""))


def _has_numeric_or_spec_token(desc: str) -> bool:
    return bool(_SPEC_OR_NUM_RE.search(desc or ""))


def _has_known_keyword_desc(desc: str) -> bool:
    if _preclean_extra_tags_from_description(desc) is not None:
        return True
    from .conflict_resolution import extract_spec_signature

    return bool(extract_spec_signature(desc or "").get("type_tags"))


def _should_mark_unsafe(desc: str) -> bool:
    if _desc_token_count(desc) < 2:
        return True
    if not _has_numeric_or_spec_token(desc):
        return True
    if not _has_known_keyword_desc(desc):
        return True
    return False


def _apply_basic_type_hints(it: EBOMItem) -> EBOMItem:
    if getattr(it, "preclean_extra_tags", None):
        return it
    tags = _preclean_extra_tags_from_description(it.description or "")
    if tags:
        return replace(it, preclean_extra_tags=tags)
    return it


def _apply_preclean_flag(it: EBOMItem) -> EBOMItem:
    """Non-blocking audit: UNSAFE per deterministic rules (token/spec/keyword)."""
    if getattr(it, "preclean_flag", None):
        return it
    if getattr(it, "preclean_extra_tags", None):
        return it
    if _should_mark_unsafe(it.description or ""):
        return replace(it, preclean_flag="UNSAFE")
    return it


def clean_ebom_input(rows: Sequence[EBOMItem]) -> Tuple[List[EBOMItem], Dict[str, Any]]:
    """
    Return (cleaned_rows, report) with removed_rows (reason per drop) and merge notes.
    """
    removed: List[Dict[str, Any]] = []
    working: List[EBOMItem] = []

    for it in rows:
        code = (it.item_code or "").strip()
        parent_opt = _norm_parent_raw(it.parent)
        it = replace(it, parent=parent_opt)

        if not code:
            removed.append({**_snapshot(it), "reason": "empty_item_code"})
            continue
        try:
            q = float(it.qty)
        except (TypeError, ValueError):
            removed.append({**_snapshot(it), "reason": "invalid_qty"})
            continue
        if q <= 0:
            removed.append({**_snapshot(it), "reason": "qty_le_zero"})
            continue
        if _is_noise_row(it):
            removed.append({**_snapshot(it), "reason": "noise_row"})
            continue

        it = replace(it, item_code=code, qty=q)
        it = _normalize_units(it)
        working.append(it)

    valid_codes = {x.item_code.strip() for x in working}

    fixed_orphans: List[EBOMItem] = []
    for it in working:
        p = _norm_parent_raw(it.parent)
        if p is None:
            fixed_orphans.append(it)
            continue
        if p in valid_codes or p.upper() == "FINAL":
            fixed_orphans.append(it)
            continue
        new_p = _remap_parent(p, valid_codes)
        fixed_orphans.append(replace(it, parent=new_p))

    working = fixed_orphans

    # Deduplicate exact lines: same item_code, parent, unit_base, and description
    # (casefold). ≤2% qty spread → keep max qty; different parents/specs stay for resolution.
    def pkey(it: EBOMItem) -> Tuple[str, str, str, str]:
        pn = _norm_parent_raw(it.parent)
        par = "FINAL" if pn is None else pn
        d = (it.description or "").strip().casefold()
        return (it.item_code.strip(), par, _unit_base(it.unit), d)

    buckets: Dict[Tuple[str, str, str, str], List[EBOMItem]] = defaultdict(list)
    for it in working:
        buckets[pkey(it)].append(it)

    deduped: List[EBOMItem] = []
    for key in sorted(buckets.keys()):
        grp = sorted(buckets[key], key=lambda x: (x.description, id(x)))
        if len(grp) == 1:
            deduped.append(_apply_preclean_flag(_apply_basic_type_hints(grp[0])))
            continue
        qtys = [float(x.qty) for x in grp]
        mx, mn = max(qtys), min(qtys)
        spread = (mx - mn) / mx if mx > 0 else 0.0
        if spread <= 0.02:
            keeper = max(grp, key=lambda x: (float(x.qty), len(x.description or "")))
            for x in grp:
                if x is not keeper:
                    removed.append({**_snapshot(x), "reason": "dedupe_exact_match", "detail": "qty_within_2pct"})
            deduped.append(_apply_preclean_flag(_apply_basic_type_hints(replace(keeper, qty=mx))))
        else:
            for x in grp:
                deduped.append(_apply_preclean_flag(_apply_basic_type_hints(x)))

    report: Dict[str, Any] = {
        "removed_rows": removed,
        "cleaned_count": len(deduped),
        "removed_count": len(removed),
    }
    return deduped, report
