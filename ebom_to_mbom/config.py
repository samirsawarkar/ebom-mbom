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

# ── Odoo connection ───────────────────────────────────────────────────────────
ODOO_URL: str = os.getenv("ODOO_URL", "http://localhost:8069")
ODOO_DB: str = os.getenv("ODOO_DB", "")
ODOO_USER: str = os.getenv("ODOO_USER", "")
ODOO_PASSWORD: str = os.getenv("ODOO_PASSWORD", "")
DATA_DIR = BASE_DIR / "data"
RULES_FILE = DATA_DIR / "rules.json"


def load_rules() -> dict:
    """Load rule definitions from data/rules.json."""
    if not RULES_FILE.exists():
        raise FileNotFoundError(f"Rules file not found: {RULES_FILE}")
    with open(RULES_FILE, "r", encoding="utf-8") as f:
        return json.load(f)
