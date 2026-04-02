# CONTEXT.md — Project Definition

## SCOPE LOCK (MANDATORY)

* This file defines what gets built.
* If a request is not in this CONTEXT.md, it does NOT get built.
* Agents cannot expand scope without explicit user approval.
* Post-MVP features must be explicitly marked as non-goals.

---

# Ebom_Mbom — EBOM → MBOM (controlled evolution)

## Project Name
Ebom_Mbom

## One-Line Description
Existing Python/Flask pipeline converts Engineering BOM (CSV/JSON) to Manufacturing BOM via JSON rules, optional Odoo XML-RPC push — evolve with **minimal architecture change**, no new infra.

---

## Problem
The system works end-to-end (EBOM → classification → MBOM → optional Odoo). Gaps: manufacturing-style transformations (phantom, consumables), real confidence scoring, and evaluation against manual MBOMs. Work must extend the current design without rewriting it.

---

## Goals (controlled evolution — not rebuild)
- [ ] Preserve current data flow and public surfaces unless explicitly agreed
- [ ] Add transformation, confidence, and evaluation as **optional layers** with clear hooks
- [ ] Keep stack: Python, Flask, `ebom_to_mbom` package, JSON rules, Odoo client

## Non-Goals (explicit)
- No Docker, Celery, Redis, or new deployment/runtime dependencies for core path
- No wholesale rewrite of `rule_engine`, `mbom_generator`, or `convertor` contracts without approval
- No change to “existing code is source of truth” principle for current behavior

---

## Users
| Type        | Core Need                                      | Volume   |
|-------------|------------------------------------------------|----------|
| Developer   | Safe extension path, tests, clear integration  | small    |
| Operator    | Upload / API → MBOM → optional Odoo push       | small    |

---

## Core Features (already shipped — maintain)
1. EBOM ingest (CSV, JSON, dict list / Fusion API body)
2. Rule-only classification → MBOM tree + ASCII + `to_dict()`
3. Optional Odoo push via XML-RPC

## Post-MVP / next evolution (in scope for planning only until built)
- Transformation layer (phantom, consumables semantics)
- Confidence scoring (per item / per assembly / run)
- Evaluation vs manual MBOM (metrics, diff)

---

## Tech Stack
| Layer      | Choice                          | Reason                                      |
|------------|---------------------------------|---------------------------------------------|
| Language   | Python 3.x                      | Existing codebase                           |
| Web        | Flask                           | `app.py`                                    |
| Rules      | `data/rules.json`               | category_map, keywords, assemblies          |
| ERP        | Odoo XML-RPC (`odoo_client.py`) | Optional push                               |
| Package    | `ebom_to_mbom`                  | models, rule_engine, mbom_generator, convertor |

---

## Constraints
- Solo / small team; **minimal diffs** to existing modules
- No new infra on the critical path
- Existing tests and CLI/Web behavior must remain valid unless versioning intentional changes

---

## Success Criteria
An evolution is successful when:
- [ ] Default pipeline output matches prior behavior (regression tests pass)
- [ ] New capabilities are opt-in or additive (flags / new modules / thin hooks)
- [ ] Integration points are documented (single orchestration choke point preferred: `Convertor`)

---

## Architecture Notes
- Orchestration: `Convertor.convert` / `convert_from_items` → `RuleEngine.process_all` → `MBOMGenerator.generate` → `ConversionResult`
- Rules: `config.load_rules()` → `data/rules.json`
- Odoo: `Convertor.push_to_odoo` → `OdooClient.push_mbom(M BOMTree)`
