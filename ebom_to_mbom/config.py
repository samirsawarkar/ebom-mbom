"""
ebom_to_mbom/config.py
Loads environment variables and rule definitions.
"""
import json
import os
from pathlib import Path

from dotenv import load_dotenv

# ── Paths ─────────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _env_strip(key: str, default: str = "") -> str:
    raw = os.getenv(key, default)
    if raw is None:
        return default
    return str(raw).strip()


# ── Odoo connection ───────────────────────────────────────────────────────────
ODOO_URL: str = _env_strip("ODOO_URL", "http://localhost:8069")
ODOO_DB: str = _env_strip("ODOO_DB", "")
ODOO_USER: str = _env_strip("ODOO_USER", "")
ODOO_PASSWORD: str = _env_strip("ODOO_PASSWORD", "")
# Odoo 19+ External JSON-2 API (Authorization: bearer …). When set, push uses JSON-2 instead of XML-RPC.
ODOO_API_KEY: str = _env_strip("ODOO_API_KEY", "")
DATA_DIR = BASE_DIR / "data"
RULES_FILE = DATA_DIR / "rules.json"


def load_rules() -> dict:
    """Load rule definitions from data/rules.json."""
    if not RULES_FILE.exists():
        raise FileNotFoundError(f"Rules file not found: {RULES_FILE}")
    with open(RULES_FILE, "r", encoding="utf-8") as f:
        return json.load(f)
