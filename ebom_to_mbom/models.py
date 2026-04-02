"""
ebom_to_mbom/models.py
Data models for EBOM items and MBOM tree structure.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class EBOMItem:
    """Represents a single row from the Engineering BOM."""
    item_code: str
    description: str
    qty: float
    unit: str
    category: str = ""          # Optional — inferred by rule engine if blank
    parent: Optional[str] = None  # EBOM parent ref (e.g. FINAL, SA-001); used by phantom collapse
    # Phase 6 — set when this row is the result of merging duplicates
    merge_source_items: Optional[List[Dict[str, Any]]] = None
    resolution_confidence: Optional[float] = None
    # "deduplicated" | "summed" — how qty was resolved when merging duplicate rows
    merge_type: Optional[str] = None
    original_item_code: Optional[str] = None
    resolution_applied: bool = False
    # Pre-clean layer: optional hints merged into spec extraction (deterministic only)
    preclean_extra_tags: Optional[Tuple[str, ...]] = None
    # Audit / UI only — never blocks ERP (e.g. weak description, no type keyword)
    preclean_flag: Optional[str] = None
    # Snapshot of extract_spec type_tags at pipeline entry (before normalize); enforced in safety.
    original_type_tags: Optional[Tuple[str, ...]] = None

    def to_dict(self) -> dict:
        d = {
            "item_code": self.item_code,
            "description": self.description,
            "qty": self.qty,
            "unit": self.unit,
            "category": self.category,
        }
        if self.parent is not None:
            d["parent"] = self.parent
        if self.merge_source_items is not None:
            d["merge_source_items"] = self.merge_source_items
        if self.resolution_confidence is not None:
            d["resolution_confidence"] = self.resolution_confidence
        if self.merge_type is not None:
            d["merge_type"] = self.merge_type
        if self.original_item_code is not None:
            d["original_item_code"] = self.original_item_code
        if self.resolution_applied:
            d["resolution_applied"] = self.resolution_applied
        if self.preclean_extra_tags is not None:
            d["preclean_extra_tags"] = list(self.preclean_extra_tags)
        if self.preclean_flag:
            d["preclean_flag"] = self.preclean_flag
        if self.original_type_tags is not None:
            d["original_type_tags"] = list(self.original_type_tags)
        return d


@dataclass
class Assembly:
    """Represents one manufacturing assembly (Level 1 of MBOM)."""
    code: str
    name: str
    level: int
    components: List[EBOMItem] = field(default_factory=list)

    def add_component(self, item: EBOMItem):
        self.components.append(item)

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "name": self.name,
            "level": self.level,
            "components": [c.to_dict() for c in self.components],
        }


@dataclass
class MBOMTree:
    """The complete Manufacturing BOM with final product at root."""
    product_code: str
    product_name: str
    level: int = 0
    assemblies: List[Assembly] = field(default_factory=list)
    unclassified: List[EBOMItem] = field(default_factory=list)
    hierarchy: List["MBOMNode"] = field(default_factory=list)

    def add_assembly(self, assembly: Assembly):
        self.assemblies.append(assembly)

    @staticmethod
    def count_hierarchy_nodes(nodes: List["MBOMNode"]) -> int:
        n = 0
        for node in nodes:
            n += 1
            n += MBOMTree.count_hierarchy_nodes(node.children)
        return n

    @property
    def total_components(self) -> int:
        if self.hierarchy:
            return self.count_hierarchy_nodes(self.hierarchy) + len(self.unclassified)
        return sum(len(a.components) for a in self.assemblies) + len(self.unclassified)

    def to_dict(self) -> dict:
        d = {
            "product_code": self.product_code,
            "product_name": self.product_name,
            "level": self.level,
            "assemblies": [a.to_dict() for a in self.assemblies],
            "unclassified": [u.to_dict() for u in self.unclassified],
            "summary": self.summary,
        }
        if self.hierarchy:
            d["hierarchy"] = [n.to_dict() for n in self.hierarchy]
        return d

    @property
    def summary(self) -> Dict[str, Any]:
        return {
            "total_assemblies": len(self.assemblies),
            "total_components": self.total_components,
            "unclassified_count": len(self.unclassified),
        }


@dataclass
class ClassifiedItem:
    """An EBOM item with its computed assembly assignment."""
    item: EBOMItem
    assembly_code: str
    assembly_name: str
    # Instrumentation (Phase 1): set by RuleEngine; optional for backward-compatible construction
    confidence: Optional[int] = None
    reason: Optional[str] = None
    # Phase 2 — transformation prep (tagging only; no structural change yet)
    is_phantom: bool = False
    is_consumable: bool = False
    transformation_applied: List[str] = field(default_factory=list)

    @property
    def item_code(self) -> str:
        return self.item.item_code


@dataclass
class MBOMNode:
    """One line in the hierarchical MBOM (Phase 5 — parent-aware tree)."""
    classified: "ClassifiedItem"
    children: List["MBOMNode"] = field(default_factory=list)

    @property
    def item(self) -> EBOMItem:
        return self.classified.item

    def to_dict(self) -> dict:
        d = self.classified.item.to_dict()
        d["assembly_code"] = self.classified.assembly_code
        d["assembly_name"] = self.classified.assembly_name
        if self.children:
            d["children"] = [ch.to_dict() for ch in self.children]
        return d


@dataclass
class GenerationResult:
    """
    Returned by MBOMGenerator.generate().
    Provides a flat .assemblies list and .ascii_tree for convenience,
    plus the underlying .mbom MBOMTree (with .summary etc.).
    """
    mbom: MBOMTree
    ascii_tree: str = ""
    generation_warnings: List[str] = field(default_factory=list)

    @property
    def assemblies(self) -> List[Assembly]:
        """Flat list of all assemblies (including MISC) in the MBOM tree."""
        return self.mbom.assemblies

    @property
    def product_code(self) -> str:
        return self.mbom.product_code

    @property
    def product_name(self) -> str:
        return self.mbom.product_name

    @property
    def summary(self) -> Dict[str, Any]:
        return self.mbom.summary


@dataclass
class ConversionResult:
    """
    Returned by Convertor.convert().
    .mbom is an MBOMTree (with .assemblies, .summary, .to_dict()).
    .ascii_tree and .classification_report are top-level for convenience.
    .classification_details — observability (item_code, assembly, confidence, reason).
    .normalization_report — Phase 6 merge / conflict trace.
    """
    mbom: MBOMTree
    classification_report: Dict[str, Any] = field(default_factory=dict)
    ascii_tree: str = ""
    classification_details: List[Dict[str, Any]] = field(default_factory=list)
    normalization_report: Dict[str, Any] = field(default_factory=dict)
    resolution_report: Dict[str, Any] = field(default_factory=dict)
    decision_traces: List[Dict[str, Any]] = field(default_factory=list)
    generation_warnings: List[str] = field(default_factory=list)
    # Post-transform classified rows (not serialized in to_dict; used for ERP validation)
    classified_items: List["ClassifiedItem"] = field(default_factory=list)
    rejected_items: List[Dict[str, Any]] = field(default_factory=list)
    status: str = "success"
    production_safety_report: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "mbom": self.mbom.to_dict(),
            "classification_report": self.classification_report,
            "classification_details": self.classification_details,
            "normalization_report": self.normalization_report,
            "resolution_report": self.resolution_report,
            "rejected_items": self.rejected_items,
            "status": self.status,
        }
        if self.decision_traces:
            d["decision_traces"] = self.decision_traces
        if self.generation_warnings:
            d["generation_warnings"] = self.generation_warnings
        if self.production_safety_report:
            d["production_safety_report"] = self.production_safety_report
        return d
