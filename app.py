"""
app.py — Flask web application for EBOM → MBOM conversion.

Routes:
  GET  /                        → React SPA (after `frontend` build)
  GET  /mbom                    → SPA shell
  POST /api/web/convert         → JSON conversion + token (SPA)
  POST /convert                 → Legacy: process file, render Jinja result
  POST /push-to-odoo            → Push a stored MBOM to Odoo
  POST /api/fusion/push-ebom    → JSON EBOM from Fusion → convert → push to Odoo
"""
import logging
import os
import uuid
from pathlib import Path

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, send_from_directory, url_for

from ebom_to_mbom import Convertor
from ebom_to_mbom.odoo_client import OdooError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

_ROOT = Path(__file__).resolve().parent
_DIST = _ROOT / "frontend" / "dist"

app = Flask(__name__, static_folder=None)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "dev-secret-key-change-me")

UPLOAD_FOLDER = Path("uploads")
UPLOAD_FOLDER.mkdir(exist_ok=True)
ALLOWED_EXTENSIONS = {".csv", ".json"}

convertor = Convertor()

# In-memory result store (keyed by session token). Lost on process restart; removed after a successful Odoo push.
# The SPA keeps conversion in sessionStorage, so re-hydrate via POST /api/web/preview (same token + items) before push.
_result_store: dict = {}


def allowed_file(filename: str) -> bool:
    return Path(filename).suffix.lower() in ALLOWED_EXTENSIONS


def _spa_index():
    index = _DIST / "index.html"
    if not index.is_file():
        return (
            "Frontend not built. Run: cd frontend && npm install && npm run build",
            503,
            {"Content-Type": "text/plain; charset=utf-8"},
        )
    return send_from_directory(_DIST, "index.html")


# ── API (register before SPA catch-all) ───────────────────────────────────────


@app.route("/api/web/convert", methods=["POST"])
def api_web_convert():
    """Multipart upload: same rules as POST /convert; returns full conversion JSON."""
    if "ebom_file" not in request.files:
        return jsonify({"ok": False, "error": "No file selected."}), 400

    file = request.files["ebom_file"]
    if file.filename == "" or not allowed_file(file.filename):
        return jsonify({"ok": False, "error": "Please upload a valid .csv or .json file."}), 400

    token = uuid.uuid4().hex
    suffix = Path(file.filename).suffix
    save_path = UPLOAD_FOLDER / f"{token}{suffix}"
    file.save(save_path)

    try:
        if save_path.suffix.lower() == ".csv":
            ebom = convertor.read_csv(save_path)
        elif save_path.suffix.lower() == ".json":
            ebom = convertor.read_json(save_path)
        else:
            return jsonify({"ok": False, "error": "Unsupported file type."}), 400
        source_items = [it.to_dict() for it in ebom]
        result = convertor.convert_from_items(source_items)
    except (FileNotFoundError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    finally:
        save_path.unlink(missing_ok=True)

    _result_store[token] = result
    return jsonify(
        {
            "ok": True,
            "token": token,
            "source_items": source_items,
            "conversion": result.to_dict(),
        }
    )


@app.route("/api/web/preview", methods=["POST"])
def api_web_preview():
    """
    Re-run full EBOM→MBOM pipeline from edited rows (local single-user console).
    Updates in-memory result for the same token so Push uses the latest conversion.
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"ok": False, "error": "Expected JSON object"}), 400
    token = (body.get("token") or "").strip()
    items = body.get("items")
    if not token:
        return jsonify({"ok": False, "error": "Missing token"}), 400
    if not isinstance(items, list):
        return jsonify({"ok": False, "error": "items must be a non-empty array"}), 400
    if not items:
        return jsonify({"ok": False, "error": "items must be a non-empty array"}), 400
    try:
        result = convertor.convert_from_items(items)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    _result_store[token] = result
    return jsonify({"ok": True, "conversion": result.to_dict()})


@app.route("/api/fusion/push-ebom", methods=["POST"])
def fusion_push_ebom():
    """
    Accepts JSON: {"items": [{item_code, description, qty, unit?, category?}, ...]}.
    Runs the same Convertor pipeline as file upload, then pushes MBOM to Odoo.
    Optional auth: set FUSION_API_TOKEN in .env and send header X-Fusion-Token.

    Example (server on 127.0.0.1:5000; wrap array files as {"items": [...]}):

        curl -s -X POST http://127.0.0.1:5000/api/fusion/push-ebom \\
          -H "Content-Type: application/json" \\
          -H "X-Fusion-Token: YOUR_TOKEN_IF_ENV_SET" \\
          -d '{"items":[{"item_code":"RM-001","description":"Steel Sheet","qty":10,"unit":"kg","category":"mechanical"}]}'
    """
    if not _fusion_token_ok():
        return jsonify({"ok": False, "error": "Unauthorized"}), 401

    if not request.is_json:
        return jsonify({"ok": False, "error": "Expected Content-Type: application/json"}), 415

    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"ok": False, "error": "Invalid JSON body"}), 400

    items = body.get("items")
    if not isinstance(items, list):
        return jsonify({"ok": False, "error": "JSON body must contain an 'items' array"}), 400

    try:
        result = convertor.convert_from_items(items)
        summary = convertor.push_to_odoo(result)
        return jsonify({"ok": True, "summary": summary})
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except OdooError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500
    except Exception as exc:
        logging.exception("fusion_push_ebom failed")
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.route("/push-to-odoo", methods=["POST"])
def push_to_odoo():
    token = request.form.get("token", "")
    result = _result_store.get(token)
    if not result:
        return jsonify(
            {
                "ok": False,
                "code": "result_not_in_store",
                "error": (
                    "Server has no conversion for this token (Flask restart, successful push earlier, or new browser tab). "
                    "The app will re-sync from your grid when possible; otherwise re-run conversion or re-upload."
                ),
            }
        ), 400

    try:
        summary = convertor.push_to_odoo(result)
        # Clean up after successful push
        _result_store.pop(token, None)
        return jsonify({"ok": True, "summary": summary})
    except OdooError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500
    except Exception as exc:
        logging.exception("push_to_odoo failed")
        return jsonify({"ok": False, "error": str(exc)}), 500


# ── Legacy Jinja ──────────────────────────────────────────────────────────────


@app.route("/convert", methods=["POST"])
def convert():
    if "ebom_file" not in request.files:
        flash("No file selected.", "danger")
        return redirect(_legacy_index_url())

    file = request.files["ebom_file"]
    if file.filename == "" or not allowed_file(file.filename):
        flash("Please upload a valid .csv or .json file.", "danger")
        return redirect(_legacy_index_url())

    # Save uploaded file temporarily
    token = uuid.uuid4().hex
    suffix = Path(file.filename).suffix
    save_path = UPLOAD_FOLDER / f"{token}{suffix}"
    file.save(save_path)

    try:
        result = convertor.convert(save_path)
    except (FileNotFoundError, ValueError) as exc:
        flash(f"Conversion error: {exc}", "danger")
        return redirect(_legacy_index_url())
    finally:
        save_path.unlink(missing_ok=True)

    # Store result in server memory for the push step
    _result_store[token] = result

    return render_template(
        "result.html",
        token=token,
        mbom=result.mbom.to_dict(),
        ascii_tree=result.ascii_tree,
        report=result.classification_report,
    )


def _legacy_index_url() -> str:
    """Redirect legacy form posts to SPA when built, else Jinja index."""
    if (_DIST / "index.html").is_file():
        return "/"
    return url_for("legacy_index")


@app.route("/legacy", methods=["GET"])
def legacy_index():
    return render_template("index.html")


# ── SPA static + shell ─────────────────────────────────────────────────────────


@app.route("/assets/<path:filename>")
def spa_assets(filename):
    assets_dir = _DIST / "assets"
    if not assets_dir.is_dir():
        abort(404)
    return send_from_directory(assets_dir, filename)


@app.route("/", methods=["GET"])
def spa_root():
    if not (_DIST / "index.html").is_file():
        return render_template("index.html")
    return _spa_index()


@app.route("/mbom", methods=["GET"])
def spa_mbom():
    if not (_DIST / "index.html").is_file():
        abort(404)
    return _spa_index()


@app.route("/<path:path>")
def spa_catchall(path: str):
    if path.startswith("api/"):
        abort(404)
    if path in ("convert", "push-to-odoo"):
        abort(404)
    if path.startswith("assets/"):
        abort(404)
    if not (_DIST / "index.html").is_file():
        abort(404)
    return _spa_index()


def _fusion_token_ok() -> bool:
    """If FUSION_API_TOKEN is set in the environment, require matching X-Fusion-Token header."""
    expected = os.getenv("FUSION_API_TOKEN", "").strip()
    if not expected:
        return True
    return request.headers.get("X-Fusion-Token", "") == expected


if __name__ == "__main__":
    debug_mode = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    port = int(os.getenv("PORT", "5000"))
    app.run(debug=debug_mode, host="0.0.0.0", port=port)
