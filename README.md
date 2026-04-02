# EBOM → MBOM Conversion System

A final-year project that automatically converts an **Engineering Bill of Materials (EBOM)** into a **Manufacturing Bill of Materials (MBOM)** and pushes the result to **Odoo ERP** via the standard **XML-RPC** API (no extra Odoo modules; works on odoo.com SaaS).

---

## Features

| Feature | Details |
|---|---|
| **Input formats** | CSV, JSON |
| **Classification engine** | Category → strong keyword → partial keyword → error |
| **MBOM assemblies** | CH-001 · SA-001 · SA-002 · CM-001 (rule-only, no misc fallback) |
| **Output** | In-memory tree, ASCII tree, Odoo push |
| **Web UI** | Dark-themed Flask app (upload → result → push) |
| **CLI** | Batch processing with `--push-to-odoo` |

---

## Quick Start

```bash
# 1. Clone & enter project
cd "Ebom_Mbom"

# 2. Create virtual environment
python3 -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Environment
cp .env.example .env
# Odoo (only if you push): ODOO_URL, ODOO_DB, ODOO_USER, ODOO_PASSWORD
# Optional: FLASK_SECRET_KEY, FUSION_API_TOKEN, PORT (default 5000)

# 5. Run the web app
python app.py
```

Open `http://localhost:5000`, or the port from `PORT` in `.env`. Classification rules live in [`data/rules.json`](data/rules.json) (shipped under `data/`; required for conversion). **Odoo is optional** until you push: set `ODOO_*` in `.env` for the web **Push to Odoo** action, `python cli.py --input … --push-to-odoo`, or `POST /api/fusion/push-ebom` (Fusion add-in). If you set `FUSION_API_TOKEN`, send the same value in the `X-Fusion-Token` header. Optional: `pytest tests/ -v` (see **Running Tests** below).

---

## CLI Usage

```bash
# Convert a CSV and print the tree
python cli.py --input data/sample_ebom.csv

# Convert and push to Odoo
python cli.py --input data/sample_ebom.csv --push-to-odoo

# Save JSON output
python cli.py --input data/sample_ebom.csv --output result.json

# Use JSON input
python cli.py --input data/sample_ebom.json
```

---

## Project Structure

```
Ebom_Mbom/
├── ebom_to_mbom/
│   ├── __init__.py          # Exports Convertor
│   ├── config.py            # Env loading
│   ├── models.py            # EBOMItem, MBOMItem, Assembly
│   ├── rule_engine.py       # Classification logic
│   ├── mbom_generator.py    # Tree builder
│   ├── odoo_client.py       # Odoo XML-RPC client
│   └── convertor.py         # Main orchestrator
├── data/
│   ├── sample_ebom.csv
│   ├── sample_ebom.json
│   └── rules.json
├── templates/
│   ├── index.html
│   └── result.html
├── tests/
│   ├── test_rule_engine.py
│   ├── test_mbom_generator.py
│   └── test_convertor.py
├── app.py
├── cli.py
├── requirements.txt
└── .env.example
```

---

## Assembly Mapping (`data/rules.json`)

| Code | Assembly Name |
|------|--------------|
| CH-001 | Chassis & Housing |
| SA-001 | Power & Electrical |
| SA-002 | Control & Sensing |
| CM-001 | Cooling Module |

Classification order: **category → strong keyword (token/phrase) → partial keyword (substring) → error** (no silent misc).

---

## Running Tests

```bash
pytest tests/ -v
pytest tests/ -v --cov=ebom_to_mbom
```

---

## Odoo Integration

Uses Odoo’s built-in **XML-RPC** endpoints (`/xmlrpc/2/common`, `/xmlrpc/2/object`) with `execute_kw` for `product.product`, `mrp.bom`, and `mrp.bom.line`. **Manufacturing** must be installed on the database. Set `ODOO_URL`, `ODOO_DB`, `ODOO_USER`, and `ODOO_PASSWORD` in `.env` before pushing. On **Odoo 17+**, goods use `type=consu` and **Track inventory** (`is_storable`); the legacy value `product` is invalid (e.g. Odoo 19).
