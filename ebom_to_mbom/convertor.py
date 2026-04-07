"""
ebom_to_mbom/convertor.py
Strict EBOM gatekeeper pipeline.
Flow: parse -> normalize -> validate -> classify -> always build MBOM from EBOM parent field
      (strict gate BLOCK affects status / ERP only, not tree preview).
"""
import csv
import json
import logging
from pathlib import Path
from typing import Any, Union

from .mbom_generator import MBOMGenerator
from .models import ClassifiedItem, ConversionResult, EBOMItem
from .odoo_client import OdooClient, OdooError
from .rule_engine import RuleEngine
from .strict_gatekeeper import normalize_items_strict, validate_ebom_strict

logger = logging.getLogger(__name__)

# CSV / API rows may use alternate column names (Excel exports, PLM fields).
_ITEM_CODE_KEYS = ("item_code", "part_number", "part_no", "sku", "code")


def _normalized_field_map(d: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        nk = str(k).strip().lstrip("\ufeff").lower().replace(" ", "_")
        if nk not in out:
            out[nk] = v
    return out


def _first_non_empty_str(norm: dict[str, Any], *candidates: str) -> str:
    for c in candidates:
        if c not in norm:
            continue
        v = norm[c]
        if v is None:
            continue
        s = str(v).strip()
        if s:
            return s
    return ""


def _coalesce_present(norm: dict[str, Any], *candidates: str) -> Any:
    for c in candidates:
        if c not in norm:
            continue
        v = norm[c]
        if v is None:
            continue
        if isinstance(v, str) and not v.strip():
            continue
        return v
    return None


def _log_high_severity_normalization_conflicts(normalization_report: dict[str, Any]) -> None:
    for c in (normalization_report or {}).get("notes") or []:
        logger.info("Strict normalize: %s", c)


def _decision_traces(classified: list[ClassifiedItem]) -> list[dict[str, Any]]:
    """Explainability payload per line after normalize + classify + transform."""
    rows: list[dict[str, Any]] = []
    for c in classified:
        xf = list(getattr(c, "transformation_applied", None) or [])
        if getattr(c, "is_consumable", False):
            xf.append("consumable_tagged")
        if getattr(c, "is_phantom", False):
            xf.append("phantom_tagged")
        trace: dict[str, Any] = {
            "normalized": bool(c.item.merge_source_items),
            "merged_from": c.item.merge_source_items or [],
            "classification": c.assembly_code,
            "confidence": c.confidence,
            "transformation": xf,
            "final_parent": c.item.parent,
            "merge_type": c.item.merge_type,
        }
        pf = getattr(c.item, "preclean_flag", None)
        if pf:
            trace["preclean_flag"] = pf
        rows.append(
            {
                "item_code": c.item_code,
                "final_qty": c.item.qty,
                "decision_trace": trace,
            }
        )
    return rows



def _classification_details(classified: list[ClassifiedItem]) -> list[dict[str, Any]]:
    """Flat observability payload for ConversionResult (Phase 1 + 2 tags)."""
    rows: list[dict[str, Any]] = []
    for c in classified:
        row: dict[str, Any] = {
            "item_code": c.item_code,
            "assembly": c.assembly_code,
            "confidence": c.confidence,
            "reason": c.reason,
        }
        if getattr(c, "is_phantom", False):
            row["is_phantom"] = True
        if getattr(c, "is_consumable", False):
            row["is_consumable"] = True
        ta = getattr(c, "transformation_applied", None)
        if ta:
            row["transformation_applied"] = list(ta)
        if getattr(c.item, "preclean_flag", None):
            row["preclean_flag"] = c.item.preclean_flag
        rows.append(row)
    return rows


def _items_eligible_for_mbom_tree(items: list[EBOMItem]) -> list[EBOMItem]:
    """Hierarchy rows only: non-empty item_code and qty > 0 (strict gate may still flag other issues)."""
    out: list[EBOMItem] = []
    for it in items:
        code = (it.item_code or "").strip()
        if not code:
            continue
        try:
            if float(it.qty) <= 0:
                continue
        except (TypeError, ValueError):
            continue
        out.append(it)
    return out


def _classify_with_fallback(rule_engine: RuleEngine, items: list[EBOMItem]) -> tuple[list[ClassifiedItem], list[dict[str, str]]]:
    """
    Always emit one ClassifiedItem per input row; unmapped rows use UN-001 so the MBOM tree can still build.
    """
    classified: list[ClassifiedItem] = []
    fallbacks: list[dict[str, str]] = []
    un_info = rule_engine.get_assembly_info("UN-001")
    un_name = str(un_info.get("name", "Unclassified / Pending Review"))
    for item in items:
        code = (item.item_code or "").strip()
        try:
            classified.append(rule_engine.process_one(item))
        except ValueError as exc:
            fallbacks.append(
                {
                    "item_code": code,
                    "issue_type": "unclassified_material",
                    "reason": str(exc),
                }
            )
            classified.append(
                ClassifiedItem(
                    item=item,
                    assembly_code="UN-001",
                    assembly_name=un_name,
                    confidence=None,
                    reason="classification fallback: unmapped category/keywords",
                )
            )
    return classified, fallbacks


def _merge_review_issues(gate: dict[str, Any], extra: list[dict[str, str]]) -> None:
    if not extra:
        return
    rev = list(gate.get("review_issues") or [])
    rev.extend(
        {"item_code": x.get("item_code", ""), "issue_type": x.get("issue_type", ""), "reason": x.get("reason", "")}
        for x in extra
    )
    gate["review_issues"] = sorted(rev, key=lambda z: (z.get("item_code", ""), z.get("issue_type", ""), z.get("reason", "")))
    gate["summary"] = dict(gate.get("summary") or {})
    gate["summary"]["review_count"] = len(gate["review_issues"])


def _strict_summary(
    total_items: int,
    blocking_count: int,
    review_count: int = 0,
) -> dict[str, int]:
    return {
        "total_items": total_items,
        "blocking_count": blocking_count,
        "review_count": review_count,
        "valid_items": max(total_items - blocking_count, 0),
        "rejected_items": blocking_count,
    }


class Convertor:
    """
    Orchestrates the full EBOM → MBOM pipeline.

    Usage:
        conv = Convertor()
        result = conv.convert("data/sample_ebom.csv")
        print(result.to_dict())
    """

    def __init__(self):
        self._rule_engine = RuleEngine()
        self._generator = MBOMGenerator()

    # ── Readers ───────────────────────────────────────────────────────────────

    @staticmethod
    def read_csv(path: Union[str, Path]) -> list[EBOMItem]:
        """Read EBOM from a CSV file. Required columns: item_code, description, qty, unit."""
        items: list[EBOMItem] = []
        # utf-8-sig strips Excel / UTF-8 BOM so column names match (item_code not \ufeffitem_code)
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for i, row in enumerate(reader, start=2):  # row 1 = header
                try:
                    norm = _normalized_field_map(row)
                    parent_raw = _coalesce_present(norm, "parent") or ""
                    parent_val = str(parent_raw).strip() if parent_raw is not None else ""
                    parent_opt = parent_val if parent_val else None
                    item_code = _first_non_empty_str(norm, *_ITEM_CODE_KEYS)
                    description = _first_non_empty_str(
                        norm, "description", "desc", "name", "title"
                    )
                    qty_raw = _coalesce_present(norm, "qty", "quantity")
                    unit_raw = _coalesce_present(norm, "unit", "uom", "units")
                    if qty_raw is None:
                        raise ValueError("missing qty")
                    unit_s = str(unit_raw).strip() if unit_raw is not None else ""
                    if not unit_s:
                        raise ValueError("missing unit")
                    cat_raw = norm.get("category")
                    category = str(cat_raw).strip() if cat_raw is not None else ""
                    items.append(
                        EBOMItem(
                            item_code=item_code,
                            description=description,
                            qty=float(qty_raw),
                            unit=unit_s,
                            category=category,
                            parent=parent_opt,
                        )
                    )
                except (KeyError, ValueError) as exc:
                    logger.warning("Skipping row %d in CSV: %s", i, exc)
        logger.info("Loaded %d items from CSV: %s", len(items), path)
        return items

    @staticmethod
    def items_from_dicts(raw: list[dict[str, Any]]) -> list[EBOMItem]:
        """
        Build EBOMItem list from JSON-like dicts (Fusion API, HTTP body, etc.).
        Required keys per row: item_code, description, qty. Optional: unit (default pcs), category.
        """
        if not isinstance(raw, list):
            raise ValueError("Expected a list of EBOM item objects")
        items: list[EBOMItem] = []
        for i, r in enumerate(raw, start=1):
            if not isinstance(r, dict):
                raise ValueError(f"Item {i}: expected object, got {type(r).__name__}")
            try:
                norm = _normalized_field_map(r)
                pr = _coalesce_present(norm, "parent")
                ps = str(pr).strip() if pr is not None else ""
                item_code = _first_non_empty_str(norm, *_ITEM_CODE_KEYS)
                description = _first_non_empty_str(
                    norm, "description", "desc", "name", "title"
                )
                qty_raw = _coalesce_present(norm, "qty", "quantity")
                if qty_raw is None:
                    raise ValueError("missing qty")
                unit_raw = _coalesce_present(norm, "unit", "uom", "units")
                unit_s = (str(unit_raw).strip() if unit_raw is not None else "") or "pcs"
                cat_raw = norm.get("category")
                category = str(cat_raw).strip() if cat_raw is not None else ""
                items.append(
                    EBOMItem(
                        item_code=item_code,
                        description=description,
                        qty=float(qty_raw),
                        unit=unit_s,
                        category=category,
                        parent=ps if ps else None,
                    )
                )
            except KeyError as exc:
                missing = exc.args[0] if exc.args else "?"
                raise ValueError(f"Item {i}: missing required field '{missing}'") from exc
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Item {i}: invalid field values ({exc})") from exc
        logger.info("Parsed %d items from dict list", len(items))
        return items

    @staticmethod
    def read_json(path: Union[str, Path]) -> list[EBOMItem]:
        """Read EBOM from a JSON file. Expects a list of item objects."""
        with open(path, encoding="utf-8") as f:
            raw: list = json.load(f)
        items = Convertor.items_from_dicts(raw)
        logger.info("Loaded %d items from JSON: %s", len(items), path)
        return items

    # ── Main pipeline ─────────────────────────────────────────────────────────

    def convert(self, input_path: Union[str, Path]) -> ConversionResult:
        """
        Full conversion pipeline.
        Detects file type (CSV/JSON) automatically.
        Returns a ConversionResult with the MBOM tree and stats.
        """
        path = Path(input_path)
        if not path.exists():
            raise FileNotFoundError(f"Input file not found: {path}")

        # 1. Read
        if path.suffix.lower() == ".csv":
            items = self.read_csv(path)
        elif path.suffix.lower() == ".json":
            items = self.read_json(path)
        else:
            raise ValueError(f"Unsupported file type: {path.suffix}. Use .csv or .json")

        if not items:
            raise ValueError(
                "Input file is empty or has no valid rows. "
                "For CSV: save with header "
                "item_code,description,qty,unit[,category]; use UTF-8; quote fields that contain commas."
            )

        items, normalization_report = normalize_items_strict(items)
        _log_high_severity_normalization_conflicts(normalization_report)

        gate = validate_ebom_strict(items)
        safety_report: dict[str, Any] = dict(gate)
        eligible = _items_eligible_for_mbom_tree(items)
        classified, fb = _classify_with_fallback(self._rule_engine, eligible)
        _merge_review_issues(safety_report, fb)

        gen_result = self._generator.generate(classified)
        report = self._rule_engine.classification_report(classified)
        block_count = len(safety_report.get("blocking_issues") or [])
        review_count = len(safety_report.get("review_issues") or [])

        if safety_report.get("block_erp"):
            report["status"] = "BLOCKED"
            report["summary"] = _strict_summary(len(items), block_count, review_count)
            return ConversionResult(
                mbom=gen_result.mbom,
                classification_report=report,
                ascii_tree=gen_result.ascii_tree,
                classification_details=_classification_details(classified),
                normalization_report=normalization_report,
                resolution_report={},
                decision_traces=_decision_traces(classified),
                generation_warnings=list(gen_result.generation_warnings),
                classified_items=classified,
                rejected_items=[],
                status="BLOCKED",
                production_safety_report=safety_report,
            )

        report["status"] = "PASS"
        report["summary"] = _strict_summary(len(items), 0, review_count)
        return ConversionResult(
            mbom=gen_result.mbom,
            classification_report=report,
            ascii_tree=gen_result.ascii_tree,
            classification_details=_classification_details(classified),
            normalization_report=normalization_report,
            resolution_report={},
            decision_traces=_decision_traces(classified),
            generation_warnings=list(gen_result.generation_warnings),
            classified_items=classified,
            rejected_items=[],
            status="PASS",
            production_safety_report=safety_report,
        )

    def convert_from_items(self, items: list[dict[str, Any]]) -> ConversionResult:
        """
        Same pipeline as convert() but from in-memory dict rows (e.g. Fusion POST body).
        """
        ebom_items = self.items_from_dicts(items)
        if not ebom_items:
            raise ValueError(
                "No EBOM items provided. Send a non-empty 'items' array with "
                "item_code, description, qty, and optional unit, category."
            )
        ebom_items, normalization_report = normalize_items_strict(ebom_items)
        _log_high_severity_normalization_conflicts(normalization_report)
        gate = validate_ebom_strict(ebom_items)
        safety_report: dict[str, Any] = dict(gate)
        eligible = _items_eligible_for_mbom_tree(ebom_items)
        classified, fb = _classify_with_fallback(self._rule_engine, eligible)
        _merge_review_issues(safety_report, fb)

        gen_result = self._generator.generate(classified)
        report = self._rule_engine.classification_report(classified)
        block_count = len(safety_report.get("blocking_issues") or [])
        review_count = len(safety_report.get("review_issues") or [])

        if safety_report.get("block_erp"):
            report["status"] = "BLOCKED"
            report["summary"] = _strict_summary(len(ebom_items), block_count, review_count)
            return ConversionResult(
                mbom=gen_result.mbom,
                classification_report=report,
                ascii_tree=gen_result.ascii_tree,
                classification_details=_classification_details(classified),
                normalization_report=normalization_report,
                resolution_report={},
                decision_traces=_decision_traces(classified),
                generation_warnings=list(gen_result.generation_warnings),
                classified_items=classified,
                rejected_items=[],
                status="BLOCKED",
                production_safety_report=safety_report,
            )

        report["status"] = "PASS"
        report["summary"] = _strict_summary(len(ebom_items), 0, review_count)
        return ConversionResult(
            mbom=gen_result.mbom,
            classification_report=report,
            ascii_tree=gen_result.ascii_tree,
            classification_details=_classification_details(classified),
            normalization_report=normalization_report,
            resolution_report={},
            decision_traces=_decision_traces(classified),
            generation_warnings=list(gen_result.generation_warnings),
            classified_items=classified,
            rejected_items=[],
            status="PASS",
            production_safety_report=safety_report,
        )

    def push_to_odoo(self, result: ConversionResult) -> dict:
        """
        Push a ConversionResult to Odoo ERP via OdooClient.push_mbom().
        Returns a summary dict with 'product' and 'assemblies' keys.
        Raises OdooError on failure.
        """
        from .erp_validation import validate_mbom_for_erp

        ps = result.production_safety_report or {}
        if ps.get("status") == "BLOCKED" or ps.get("block_erp"):
            reasons = ps.get("blocking_issues") or []
            lines: list[str] = []
            for r in reasons[:25]:
                if isinstance(r, dict):
                    lines.append(
                        f"{r.get('issue_type')}:{r.get('item_code')} - {r.get('reason')}"
                    )
                else:
                    lines.append(str(r))
            tail = "\n".join(lines)
            if len(reasons) > 25:
                tail += f"\n... and {len(reasons) - 25} more"
            msg = "ERP push blocked. blocking_issues:\n" + (tail or "(none listed)")
            raise OdooError(msg)
        ok, errs, _details = validate_mbom_for_erp(result.mbom, result.classified_items)
        if not ok:
            raise OdooError("ERP validation failed:\n" + "\n".join(errs))
        client = getattr(self, "_odoo", None) or OdooClient()
        return client.push_mbom(result.mbom)
