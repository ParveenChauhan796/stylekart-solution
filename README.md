# StyleKart Returns Intelligence Engine

A backend system that turns messy, multi-platform return data into prioritised, reasoned actions for the team — built as a take-home assignment for StyleKart's first engineer role.

---

## What it does

Reads `StyleKart_Master_Data.xlsx` and runs it through 3 layers:

| Layer | What it does |
|---|---|
| **1 · Reason Normalizer** | Classifies 25+ inconsistent return reason strings into 6 clean buckets using fuzzy keyword matching |
| **2 · SKU Resolver** | Fills in the ~218 Myntra returns that had no SK_Code, using product-name fuzzy matching against the Product Master |
| **3 · Rule Engine** | Applies 6 configurable business rules per product and emits prioritised actions with explicit reasoning |

**Output:** An HTML dashboard you open in the browser, a full enriched CSV, and a JSON data file.

---

## Quickstart

### Prerequisites

- Python 3.10+
- [`uv`](https://github.com/astral-sh/uv) (recommended) or pip

### Install dependencies

```bash
# With uv (recommended)
uv init
uv add rapidfuzz openpyxl pandas

# Or with pip
pip install rapidfuzz openpyxl pandas
```

### Run

```bash
#With uv
uv run main.py

#generally
python main.py
```

That's it. The script reads from `data/` and writes to `output/`.

### View the dashboard

After running, open `output/dashboard.html` in your browser.

> **Note:** Open it directly as a file (`File → Open` in Chrome/Firefox). It loads `dashboard_data.json` from the same folder — both files must stay together.

---

## Project structure

```
stylekart_engine/
│
├── main.py                        ← Entry point. Run this.
│
├── src/
│   ├── reason_normalizer.py       ← Layer 1: fuzzy keyword classification
│   ├── sku_resolver.py            ← Layer 2: unmapped SKU resolution
│   └── rule_engine.py             ← Layer 3: policy rules + recommendations
│
├── data/
│   └── StyleKart_Master_Data.xlsx ← Input (all sheets read from here)
│
└── output/                        ← Generated on first run
    ├── dashboard.html             ← Open this in your browser ← START HERE
    ├── dashboard_data.json        ← Data powering the dashboard
    └── returns_enriched.csv       ← Full 1,800-row enriched returns dataset
```

---

## Input / Output

**Input:** `data/StyleKart_Master_Data.xlsx`
The engine reads three sheets:
- `Returns_Feb` — 1,800 return records for February
- `Product_Master` — 620 products (used for SKU resolution and rule context)
- `Inventory_Live` — 485 SKU inventory counts (oversell risk snapshot)

**Output:**

| File | What it contains |
|---|---|
| `output/dashboard.html` | Interactive dashboard — KPIs, reason breakdown, sortable/filterable product table with one-click action drill-down |
| `output/dashboard_data.json` | Structured JSON powering the dashboard (regenerated each run) |
| `output/returns_enriched.csv` | Original returns data enriched with `canonical_reason`, `reason_confidence`, `needs_llm_review` columns. PII stripped. |

---

## Rules reference

| Rule | Trigger | Action |
|---|---|---|
| R1a | Return rate ≥ 45% | URGENT — delist review |
| R1b | Return rate ≥ 30% | HIGH — return rate review |
| R2 | SIZE_ISSUE > 40% of returns AND no size chart | HIGH — fix listing |
| R3 | NOT_AS_SHOWN > 40% of returns | HIGH — fix images/description |
| R4 | Non-sellable returns > 30% | HIGH — quality audit |
| R5 | Effective margin/unit ≤ 0 after commission + return costs | URGENT — pricing review |
| R6 | CHANGED_MIND > 25% of returns | MEDIUM — demand/pricing signal |

All thresholds are constants at the top of `src/rule_engine.py` — tune them without touching rule logic.

---

## Design decisions

**Why fuzzy keyword matching instead of an LLM for return classification?**

Keyword fuzzy matching is deterministic (same input → same output always), zero cost per request, sub-millisecond, and fully auditable — you can see exactly which keyword triggered each classification. An LLM adds latency and per-token cost that compounds at scale.

The system is designed for both: fuzzy matching handles real-time/daily returns, and the `NEEDS_REVIEW` flag on low-confidence records marks them for optional LLM batch processing offline. This is the right architecture — don't burn LLM compute on problems rules can solve.

**Why returns over inventory sync?**

Inventory sync requires live API credentials for Shopify, Myntra, and Ajio. A script without real platform integration is pretend engineering. Returns analysis is fully solvable from the data provided and addresses a root cause: lower return rates directly reduce the reverse-logistics cost that compounds the overselling problem.

---

## What's not built (Phase 2)

- **Inventory sync service** — Needs platform API credentials. Right design: scheduled Celery job, diffs warehouse vs platform counts, alerts on > 10% gap.
- **LLM batch processor** — Nightly job to classify `NEEDS_REVIEW` records. Plug-in point is explicit in the code.
