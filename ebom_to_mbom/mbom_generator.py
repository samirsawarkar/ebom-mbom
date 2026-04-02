"""
ebom_to_mbom/mbom_generator.py
Builds MBOM from classified items: parent-aware hierarchy (Phase 5) + legacy flat assemblies for Odoo/API.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Dict, List, Optional, Set

from .config import load_rules
from .models import Assembly, ClassifiedItem, GenerationResult, MBOMNode, MBOMTree

logger = logging.getLogger(__name__)

_ROOT = "FINAL"


class MBOMGenerator:
    """
    Generates MBOMTree from ClassifiedItems.

    Primary structure: ``mbom.hierarchy`` (parent → tree, root = FINAL).
    Legacy: ``mbom.assemblies`` grouped by ``assembly_code`` (Odoo push / evaluation).
    """

    def __init__(self, rules: Optional[Dict] = None):
        self._rules = rules or load_rules()
        self._assembly_defs: Dict = self._rules["assemblies"]
        self._product: Dict = self._rules["final_product"]

    def generate(self, classified_items: List[ClassifiedItem]) -> GenerationResult:
        mbom = MBOMTree(
            product_code=self._product.get("code", "PRODUCT-001"),
            product_name=self._product.get("name", "Final Product"),
        )

        warnings: List[str] = []
        children_map, _known = self._build_children_map(classified_items, warnings)
        mbom.hierarchy = self._build_subtree(_ROOT, children_map, set())

        self._fill_legacy_assemblies(mbom, classified_items)

        ascii_tree = self._build_ascii_tree(mbom)
        return GenerationResult(mbom=mbom, ascii_tree=ascii_tree, generation_warnings=warnings)

    def _build_children_map(
        self,
        items: List[ClassifiedItem],
        warnings: Optional[List[str]] = None,
    ) -> tuple[Dict[str, List[ClassifiedItem]], Set[str]]:
        warn = warnings if warnings is not None else []
        code_counts: Dict[str, int] = defaultdict(int)
        for ci in items:
            c = ci.item_code.strip()
            if c:
                code_counts[c] += 1
        for code, n in sorted(code_counts.items()):
            if n > 1:
                msg = (
                    f"Duplicate item_code {code!r}: {n} rows — each row kept as its own tree node."
                )
                logger.warning(msg)
                warn.append(msg)
        known: Set[str] = set(code_counts.keys())

        children: Dict[str, List[ClassifiedItem]] = {}

        for ci in items:
            pk = self._parent_bucket(ci, known)
            children.setdefault(pk, []).append(ci)

        for pk, bucket in children.items():
            by_ic: Dict[str, List[ClassifiedItem]] = defaultdict(list)
            for c in bucket:
                by_ic[c.item_code.strip()].append(c)
            for ic, lst in by_ic.items():
                if len(lst) > 1:
                    msg = (
                        f"Duplicate item_code {ic!r} under parent {pk!r}: {len(lst)} sibling rows "
                        "(ERP push should be blocked until resolved)."
                    )
                    logger.warning(msg)
                    warn.append(msg)

        return children, known

    @staticmethod
    def _parent_bucket(ci: ClassifiedItem, known_codes: Set[str]) -> str:
        p = ci.item.parent
        if p is None:
            return _ROOT
        s = str(p).strip()
        if not s or s.upper() == "FINAL":
            return _ROOT
        if s not in known_codes:
            return _ROOT
        return s

    def _build_subtree(
        self,
        parent_code: str,
        children_map: Dict[str, List[ClassifiedItem]],
        path: Set[str],
    ) -> List[MBOMNode]:
        out: List[MBOMNode] = []
        for ci in children_map.get(parent_code, []):
            ic = ci.item_code.strip()
            if ic in path:
                logger.warning("Circular parent reference involving %r — skipping edge", ic)
                continue
            sub = self._build_subtree(ic, children_map, path | {ic})
            out.append(MBOMNode(classified=ci, children=sub))
        return out

    def _fill_legacy_assemblies(self, mbom: MBOMTree, classified_items: List[ClassifiedItem]) -> None:
        """Flat grouping by assembly_code — keeps Odoo + evaluate_mbom working unchanged."""
        assembly_map: Dict[str, Assembly] = {}
        for ci in classified_items:
            code = ci.assembly_code
            if code not in assembly_map:
                asm_def = self._assembly_defs.get(code, {"name": ci.assembly_name, "level": 1})
                assembly_map[code] = Assembly(
                    code=code,
                    name=asm_def.get("name", ci.assembly_name),
                    level=asm_def.get("level", 1),
                )
            assembly_map[code].add_component(ci.item)

        for assembly in assembly_map.values():
            mbom.add_assembly(assembly)

    @staticmethod
    def _build_ascii_tree(mbom: MBOMTree) -> str:
        lines: List[str] = [f"[L0] {mbom.product_code} — {mbom.product_name}"]

        def walk(nodes: List[MBOMNode], prefix: str) -> None:
            for i, node in enumerate(nodes):
                last = i == len(nodes) - 1
                conn = "└── " if last else "├── "
                item = node.item
                ac = node.classified.assembly_code
                lines.append(
                    f"{prefix}{conn}{item.item_code}  {item.description}  "
                    f"qty={item.qty} {item.unit}  [{ac}]"
                )
                ext = "    " if last else "│   "
                if node.children:
                    walk(node.children, prefix + ext)

        if mbom.hierarchy:
            walk(mbom.hierarchy, "  ")
        return "\n".join(lines)

    @classmethod
    def to_ascii_tree(cls, mbom: MBOMTree) -> str:
        return cls._build_ascii_tree(mbom)
