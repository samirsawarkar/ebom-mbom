# STATE.md — Live Project State

## Current Phase
```
Phase — Controlled evolution prep (analysis complete; implementation not started)
```

---

## Current Focus (What to work on RIGHT NOW)
```
Implement safe hooks only after approval: transformation → confidence → evaluation (thin layers + tests).
```

---

## Task Priority
```
HIGH:
  - Regression baseline (pytest) before any behavior change
  - Define hook signatures in Convertor (optional pipeline steps)

MEDIUM:
  - transformation_layer module (phantom / consumables — design only until approved)
  - confidence scoring design (attach to ClassifiedItem or parallel structure)

LOW:
  - evaluation vs manual MBOM (input format + metrics)
```

---

## Active Agents (sync with project needs)
```
planner, architect, engineer, reviewer
(backend = convertor pipeline; no database agent for core MVP path)
```

---

## Completed Components
```
[x] Repo clone: ai-os alongside Ebom_Mbom
[x] Full system mapping + data model + rule/MBOM analysis (see latest agent deliverable)
[x] CONTEXT.md aligned to Ebom_Mbom + evolution constraints
```

---

## Pending Components
```
[ ] Approve hook design (Convertor extension vs preprocessor module)
[ ] transformation module (new file(s); minimal edits to convertor)
[ ] confidence module + serialization in ConversionResult (optional fields)
[ ] evaluation module + CLI/HTTP optional entry (no breaking change)
[ ] Update tests for new optional paths
```

---

## Decisions Log
| Date       | Agent     | Decision                                      | Reason                          |
|------------|-----------|-----------------------------------------------|---------------------------------|
| 2026-04-01 | architect | No rebuild; orchestration stays in Convertor | User constraint + single choke point |

---

## Known Issues
| Severity | Component   | Description                                      | Status  |
|----------|-------------|--------------------------------------------------|---------|
| low      | CLI         | Message references "Miscellaneous" but engine raises on unclassified | open    |
| low      | models      | MBOMTree.unclassified unused (fail-fast classify)| open    |
| info     | reports     | classification_report always 100% if pipeline completes | open    |

---

## Notes
- Source of truth: `ebom_to_mbom/*.py`, `data/rules.json`, `app.py`, `cli.py`
- Fusion: `POST /api/fusion/push-ebom` uses `convert_from_items` + `push_to_odoo`

---

## Post-MVP Backlog
- Richer Odoo mapping (internal refs, UoM) — only if required

---

## Last Updated
```
2026-04-01
```
