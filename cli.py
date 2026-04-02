"""
cli.py — Command-line interface for EBOM → MBOM conversion.

Usage:
  python cli.py --input data/sample_ebom.csv
  python cli.py --input data/sample_ebom.csv --output result.json
  python cli.py --input data/sample_ebom.csv --push-to-odoo
  python cli.py --input data/sample_ebom.csv --evaluate data/manual_mbom_sample.json
"""
import argparse
import json
import logging
import sys
from pathlib import Path

from ebom_to_mbom import Convertor
from ebom_to_mbom.odoo_client import OdooError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)


def main():
    parser = argparse.ArgumentParser(
        description="Convert EBOM (CSV/JSON) to multi-level MBOM and optionally push to Odoo ERP."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to EBOM file (.csv or .json)")
    parser.add_argument(
        "--output", "-o", default=None,
        help="Output JSON file path (default: prints to stdout)"
    )
    parser.add_argument(
        "--push-to-odoo", action="store_true",
        help="Push generated MBOM to Odoo ERP (requires .env credentials)"
    )
    parser.add_argument("--quiet", "-q", action="store_true", help="Suppress ASCII tree output")
    parser.add_argument(
        "--evaluate",
        metavar="MANUAL.json",
        default=None,
        help="Compare generated MBOM to manual ground-truth JSON (optional)",
    )
    args = parser.parse_args()

    conv = Convertor()

    # ── Convert ───────────────────────────────────────────────────────────────
    try:
        result = conv.convert(args.input)
    except (FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    # ── Print ASCII tree ──────────────────────────────────────────────────────
    if not args.quiet:
        print("\n" + "═" * 60)
        print("  MBOM STRUCTURE")
        print("═" * 60)
        print(result.ascii_tree)
        print()


    print(f"Status: {result.status}")
    gate = result.production_safety_report or {}
    issues = gate.get("blocking_issues") or []
    review = gate.get("review_issues") or []
    print(f"Blocking Issues: {len(issues)}")
    for row in issues[:5]:
        print(
            f"  - {row.get('item_code', '')!r} [{row.get('issue_type', '')}]: "
            f"{row.get('reason', '')[:120]}"
        )
    if len(issues) > 5:
        print(f"  ... and {len(issues) - 5} more")
    print(f"Review Issues (non-blocking): {len(review)}")
    for row in review[:5]:
        print(
            f"  ~ {row.get('item_code', '')!r} [{row.get('issue_type', '')}]: "
            f"{row.get('reason', '')[:120]}"
        )
    if len(review) > 5:
        print(f"  ... and {len(review) - 5} more")

    # ── Print classification report ───────────────────────────────────────────
    report = result.classification_report or {}
    if report:
        print(
            f"Classification: {report.get('classified', 0)}/{report.get('total_items', 0)} items mapped "
            f"({report.get('accuracy_pct', 0)}% accuracy)"
        )

    # ── Output JSON ───────────────────────────────────────────────────────────
    output_data = json.dumps(result.to_dict(), indent=2)
    if args.output:
        Path(args.output).write_text(output_data, encoding="utf-8")
        print(f"\nMBOM saved → {args.output}")
    else:
        print("\nMBOM JSON:\n" + output_data)

    # ── Evaluation vs manual MBOM (optional) ─────────────────────────────────
    if args.evaluate:
        from ebom_to_mbom.evaluation import evaluate_mbom

        man_path = Path(args.evaluate)
        if not man_path.is_file():
            print(f"ERROR: Manual MBOM file not found: {man_path}", file=sys.stderr)
            sys.exit(1)
        try:
            manual_mbom = json.loads(man_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"ERROR: Could not read manual MBOM JSON: {exc}", file=sys.stderr)
            sys.exit(1)
        ev = evaluate_mbom(
            result.mbom.to_dict(),
            manual_mbom,
            classification_details=result.classification_details,
        )
        print("\n" + "═" * 60)
        print("  EVALUATION (vs manual ground truth)")
        print("═" * 60)
        print(f"Structure Match:  {ev['structure_match']}%")
        print(f"Component Match:  {ev['component_match']}%")
        print(f"True Accuracy:    {ev['true_accuracy']}%")
        print(f"Confidence Weighted: {ev['confidence_weighted_accuracy']}%")
        print(f"Misplaced:        {ev['misplacement_count']}")
        print(f"Missing:          {ev['missing']}")
        print(f"Extra:            {ev['extra']}")
        print(f"Consumables (tagged): {ev['consumables_detected']}")
        print(f"Phantoms (tagged):    {ev['phantoms_detected']}")
        if ev.get("misplacement_count"):
            print(f"Misplaced detail: {ev['misplaced']}")
        print()
    # ── Push to Odoo ──────────────────────────────────────────────────────────
    if args.push_to_odoo:
        print("\nPushing to Odoo ERP…")
        try:
            summary = conv.push_to_odoo(result)
            print(f"  ✔  Final product id={summary['product']['id']}")
            for asm in summary["assemblies"]:
                print(f"  ✔  Assembly '{asm['name']}' bom_id={asm['bom_id']} "
                      f"({len(asm['lines'])} lines)")
            print("Push complete.")
        except OdooError as exc:
            print(f"  ✘  Odoo push failed: {exc}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
