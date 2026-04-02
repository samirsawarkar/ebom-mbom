"""
Fusion 360 add-in: flatten the active assembly to EBOM rows (CSV/JSON shape) and POST to Flask.

Field mapping (defaults):
  item_code   — custom attribute "Part Number" / "PartNumber" / "Stock Number" if present, else component.name
  description — custom attribute "Description" if present, else component.name
  qty         — product of placement counts along the occurrence tree (duplicate instances merge by summing qty)
  unit        — "pcs" (override later via custom properties if needed)
  category    — "" (server-side RuleEngine classifies like CSV uploads)

Configure API URL and optional token in fusion_config.json next to this file (same folder as manifest.json).
If the Flask server sets FUSION_API_TOKEN in .env, set api_token here and the add-in sends header X-Fusion-Token.

CLI check (with app running on api_base_url): wrap a JSON array as {"items": [...]}, e.g.
  python3 -c "import json; print(json.dumps({'items': json.load(open('data/sample_ebom.json'))}))" | ...
  curl -s -X POST http://127.0.0.1:5000/api/fusion/push-ebom -H "Content-Type: application/json" -d @payload.json
(See also app.py docstring on route fusion_push_ebom.)
"""
from __future__ import annotations

import json
import os
import traceback
import urllib.error
import urllib.request

import adsk.core  # type: ignore
import adsk.fusion  # type: ignore

ADDIN_DIR = os.path.dirname(os.path.realpath(__file__))
CONFIG_PATH = os.path.join(ADDIN_DIR, "fusion_config.json")

_CMD_ID = "EbomMbomSendEbomCmd"
_handlers: list = []


def _load_config() -> dict:
    defaults = {"api_base_url": "http://127.0.0.1:5000", "api_token": ""}
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            defaults.update({k: data[k] for k in ("api_base_url", "api_token") if k in data})
    except OSError:
        pass
    return defaults


def _get_attr(comp: adsk.fusion.Component, group: str, name: str) -> str | None:
    try:
        coll = comp.attributes
        if not coll:
            return None
        attr = coll.itemByName(group, name)
        if attr is None:
            return None
        v = attr.value
        if v is None:
            return None
        s = str(v).strip()
        return s or None
    except Exception:
        return None


def _item_code(comp: adsk.fusion.Component) -> str:
    for group, key in (
        ("", "Part Number"),
        ("", "PartNumber"),
        ("", "Stock Number"),
        ("Custom", "Part Number"),
        ("Custom", "PartNumber"),
    ):
        val = _get_attr(comp, group, key)
        if val:
            return val
    return (comp.name or "UNNAMED").strip() or "UNNAMED"


def _description(comp: adsk.fusion.Component) -> str:
    for group, key in (("", "Description"), ("Custom", "Description")):
        val = _get_attr(comp, group, key)
        if val:
            return val
    return (comp.name or "").strip() or _item_code(comp)


def _occurrence_qty(occ: adsk.fusion.Occurrence, parent_qty: float) -> float:
    q = float(parent_qty)
    try:
        if hasattr(occ, "quantity"):
            mq = occ.quantity
            if mq is not None:
                q = float(parent_qty) * float(mq)
    except (TypeError, ValueError):
        pass
    return q


def _collect_leaf_rows(root_comp: adsk.fusion.Component) -> list[dict]:
    rows: list[dict] = []

    def walk_occurrence(occ: adsk.fusion.Occurrence, parent_qty: float) -> None:
        comp = occ.component
        qty = _occurrence_qty(occ, parent_qty)
        if comp.occurrences.count == 0:
            rows.append(
                {
                    "item_code": _item_code(comp),
                    "description": _description(comp),
                    "qty": qty,
                    "unit": "pcs",
                    "category": "",
                }
            )
        else:
            for i in range(comp.occurrences.count):
                walk_occurrence(comp.occurrences.item(i), qty)

    for i in range(root_comp.occurrences.count):
        walk_occurrence(root_comp.occurrences.item(i), 1.0)
    return rows


def _merge_by_item_code(rows: list[dict]) -> list[dict]:
    merged: dict[str, dict] = {}
    for r in rows:
        key = r["item_code"]
        if key not in merged:
            merged[key] = {
                "item_code": key,
                "description": r["description"],
                "qty": float(r["qty"]),
                "unit": r.get("unit") or "pcs",
                "category": r.get("category") or "",
            }
        else:
            merged[key]["qty"] = float(merged[key]["qty"]) + float(r["qty"])
    return list(merged.values())


def _post_ebom(ui: adsk.core.UserInterface, items: list[dict]) -> None:
    cfg = _load_config()
    base = (cfg.get("api_base_url") or "http://127.0.0.1:5000").rstrip("/")
    url = base + "/api/fusion/push-ebom"
    token = (cfg.get("api_token") or "").strip()

    payload = json.dumps({"items": items}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST")
    req.add_header("Content-Type", "application/json; charset=utf-8")
    if token:
        req.add_header("X-Fusion-Token", token)

    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace") if e.fp else str(e)
        ui.messageBox("Server error (HTTP {}):\n{}".format(e.code, err_body[:2000]))
        return
    except urllib.error.URLError as e:
        ui.messageBox("Could not reach API at {}:\n{}".format(url, e.reason or e))
        return
    except Exception:
        ui.messageBox(traceback.format_exc())
        return

    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        ui.messageBox("Invalid JSON response:\n{}".format(body[:1500]))
        return

    if data.get("ok"):
        summary = data.get("summary", {})
        msg = json.dumps(summary, indent=2) if summary else "OK"
        if len(msg) > 3500:
            msg = msg[:3500] + "\n…"
        ui.messageBox("Odoo push succeeded.\n\n{}".format(msg))
    else:
        err = data.get("error") or body
        ui.messageBox("API error:\n{}".format(str(err)[:2000]))


def _send_ebom(ui: adsk.core.UserInterface) -> None:
    app = adsk.core.Application.get()
    product = app.activeProduct
    if not product:
        ui.messageBox("No active design.")
        return
    design = adsk.fusion.Design.cast(product)
    if not design:
        ui.messageBox("Active document is not a Fusion design.")
        return
    root = design.rootComponent
    rows = _collect_leaf_rows(root)
    if not rows:
        ui.messageBox("No child occurrences found under the root component. Add parts to the assembly.")
        return
    items = _merge_by_item_code(rows)
    _post_ebom(ui, items)


class _SendEbomExecuteHandler(adsk.core.CommandEventHandler):
    def notify(self, args: adsk.core.CommandEventArgs):
        ui = adsk.core.Application.get().userInterface
        try:
            _send_ebom(ui)
        except Exception:
            ui.messageBox("Send EBOM failed:\n{}".format(traceback.format_exc()))


class _SendEbomCreatedHandler(adsk.core.CommandCreatedEventHandler):
    def notify(self, args: adsk.core.CommandCreatedEventArgs):
        cmd = args.command
        ex = _SendEbomExecuteHandler()
        cmd.execute.add(ex)
        _handlers.append(ex)


def _add_command_to_panel(ui: adsk.core.UserInterface, cmd_def: adsk.core.CommandDefinition) -> None:
    candidates = [
        ("FusionSolidEnvironment", "ToolsTab", "SolidScriptsAddinsPanel"),
        ("FusionSolidEnvironment", "ToolsTab", "SolidScriptsPanel"),
    ]
    last_err: Exception | None = None
    for ws_id, tab_id, panel_id in candidates:
        try:
            ws = ui.workspaces.itemById(ws_id)
            tab = ws.toolbarTabs.itemById(tab_id)
            panel = tab.toolbarPanels.itemById(panel_id)
            panel.controls.addCommand(cmd_def, "", False)
            return
        except Exception as e:
            last_err = e
    raise RuntimeError("No toolbar panel found for add-in: {}".format(last_err))


def run(context):
    global _handlers
    _handlers = []
    ui = adsk.core.Application.get().userInterface
    try:
        existing = ui.commandDefinitions.itemById(_CMD_ID)
        if existing:
            existing.deleteMe()
    except Exception:
        pass

    cmd_def = ui.commandDefinitions.addButtonDefinition(
        _CMD_ID,
        "Send EBOM",
        "POST flat EBOM to {}/api/fusion/push-ebom".format(
            _load_config().get("api_base_url", "http://127.0.0.1:5000").rstrip("/")
        ),
        "",
    )
    created = _SendEbomCreatedHandler()
    cmd_def.commandCreated.add(created)
    _handlers.append(created)
    _add_command_to_panel(ui, cmd_def)


def stop(context):
    global _handlers
    try:
        ui = adsk.core.Application.get().userInterface
        cmd_def = ui.commandDefinitions.itemById(_CMD_ID)
        if cmd_def:
            cmd_def.deleteMe()
    except Exception:
        pass
    _handlers = []
