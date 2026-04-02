"""
ebom_to_mbom/rule_engine.py
Rule-only classification (no AI): category → strong keyword → partial keyword → ValueError.
"""
from __future__ import annotations

import logging
import re
from typing import Dict, List, Optional, Tuple

from .config import load_rules
from .models import ClassifiedItem, EBOMItem

logger = logging.getLogger(__name__)

# Phase 1 — fixed confidence bands (instrumentation only; no behavior change)
_CONF_CATEGORY = 87   # range 85–90
_CONF_STRONG = 92    # range 90–95
_CONF_PARTIAL = 68   # range 60–75


def _tokens(desc: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", desc.lower()))


class RuleEngine:
    """
    Priority:
      1. category → category_map (direct assembly code)
      2. strong keyword — whole token or phrase in description
      3. partial keyword — substring match (weaker)
      4. ValueError — no Miscellaneous fallback
    """

    def __init__(self, rules: Optional[Dict] = None):
        self._rules = rules or load_rules()
        self._category_map: Dict[str, str] = self._rules["category_map"]
        self._keywords: Dict[str, List[str]] = self._rules["keywords"]
        self._assembly_order: List[str] = self._rules.get("assembly_order") or list(
            self._rules["assemblies"].keys()
        )
        self._assemblies: Dict[str, Dict] = self._rules["assemblies"]

    def _resolve_assembly(self, item: EBOMItem) -> Tuple[str, str, int, str]:
        """
        Return (assembly_code, category_label_for_item, confidence, reason).
        category_label_for_item must match historical RuleEngine behavior exactly.
        """
        desc = item.description.lower()

        if item.category and item.category.strip():
            cat = item.category.strip().lower()
            if cat in self._category_map:
                code = self._category_map[cat]
                reason = f"category match: {cat}"
                return code, cat, _CONF_CATEGORY, reason

        strong = self._match_strong(desc)
        if strong:
            code, matched = strong
            return code, f"keyword:{code}", _CONF_STRONG, f"strong keyword match: {matched!r}"

        partial = self._match_partial(desc)
        if partial:
            code, matched = partial
            return code, f"partial:{code}", _CONF_PARTIAL, f"partial keyword match: {matched!r}"

        raise ValueError(
            f"Unclassified item: {item.item_code} — {item.description!r} "
            "(add category, extend data/rules.json keywords, or fix description)"
        )

    def _match_strong(self, desc: str) -> Optional[Tuple[str, str]]:
        """Match whole alphanumeric tokens or explicit phrases. Returns (assembly_code, matched_rule_term)."""
        tok = _tokens(desc)
        for asm in self._assembly_order:
            for word in self._keywords.get(asm, []):
                w = word.lower()
                if " " in w:
                    if w in desc:
                        return asm, word
                elif w in tok:
                    return asm, word
        return None

    def _match_partial(self, desc: str) -> Optional[Tuple[str, str]]:
        """Substring match; first hit in assembly_order wins. Returns (assembly_code, matched_rule_term)."""
        for asm in self._assembly_order:
            for word in self._keywords.get(asm, []):
                if word.lower() in desc:
                    return asm, word
        return None

    def classify(self, item: EBOMItem) -> ClassifiedItem:
        assembly_code, cat_label, confidence, reason = self._resolve_assembly(item)
        assembly_info = self._assemblies[assembly_code]
        assembly_name = assembly_info.get("name", assembly_code)
        item.category = cat_label
        return ClassifiedItem(
            item=item,
            assembly_code=assembly_code,
            assembly_name=assembly_name,
            confidence=confidence,
            reason=reason,
        )

    def get_assembly_code(self, category: str) -> Optional[str]:
        """Return assembly code for a category name, or None if unknown."""
        return self._category_map.get(category.lower())

    def get_assembly_info(self, assembly_code: str) -> Dict:
        return self._assemblies.get(assembly_code, {"name": assembly_code, "level": 1})

    def process_one(self, item: EBOMItem) -> ClassifiedItem:
        """Same as classify; used by the convertor quarantine pipeline."""
        return self.classify(item)

    def process_all(self, items: List[EBOMItem]) -> List[ClassifiedItem]:
        return [self.classify(item) for item in items]

    def classification_report(self, results: List[ClassifiedItem]) -> Dict:
        total = len(results)
        by_assembly: Dict[str, List[str]] = {}
        for r in results:
            by_assembly.setdefault(r.assembly_code, []).append(r.item_code)

        return {
            "total_items": total,
            "classified": total,
            "unclassified": 0,
            "accuracy_pct": 100.0 if total else 0.0,
            "by_assembly": by_assembly,
        }
