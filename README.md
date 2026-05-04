# StyleKart Returns Intelligence Engine

A backend pipeline that turns messy, multi-platform return data into
prioritised, reasoned recommendations.

---

## The problem

StyleKart sells on three platforms: Shopify, Myntra, and Ajio. Each one
returns data in a different format:

| Platform | Return reason format | Example |
|----------|---------------------|---------|
| Myntra   | Structured codes    | `QUALITY_DEFECT`, `SIZE_ISSUE` |
| Shopify  | Sentence-case English | `"Doesn't match description"` |
| Ajio     | Raw customer text   | `"stitching came off"`, `"husband didn't like it"` |

The result: no cross-platform return analytics, ~218 Myntra returns with
no traceable SKU, and a 31% return rate with no clear root-cause breakdown
by product.

---

## What it does

Three layers, each with a single responsibility:

```
Returns_Feb (1,800 rows)
        │
        ▼
┌───────────────────┐
│  Layer 1          │  Fuzzy keyword matching
│  Reason           │  Maps 27 unique reason strings → 6 canonical
│  Normalizer       │  categories. Handles Myntra codes, Shopify
│                   │  English, and Ajio free-text uniformly.
└────────┬──────────┘
         │  1,767 classified (98%), 33 flagged NEEDS_REVIEW
         ▼
┌───────────────────┐
│  Layer 2          │  Product-name fuzzy matching
│  SKU Resolver     │  Fills in the 218 Myntra returns that had
│                   │  no SK_Code using token_sort_ratio against
│                   │  the Product Master. 100% coverage achieved.
└────────┬──────────┘
         │  All 1,800 returns now traceable to a SKU
         ▼
┌───────────────────┐
│  Layer 3          │  6 configurable business rules
│  Rule Engine      │  Evaluates per-product metrics and emits
│                   │  prioritised actions with explicit reasoning
│                   │  and rule IDs for every recommendation.
└────────┬──────────┘
         │
         ▼
  HTML dashboard  +  enriched CSV  +  dashboard_data.json
```

---

## Quickstart

**Prerequisites:** Python 3.10+ 
```bash
#create venv
uv venv

#Activate it
#    macOS / Linux:
source .venv/bin/activate

#    Windows (PowerShell):
.venv\Scripts\Activate

#run
uv run python main.py
```

Open `output/dashboard.html` in your browser. That's it.

> The script reads from `data/StyleKart_Master_Data.xlsx` and writes
> everything to `output/`. which created automatically.

---

## Project structure

```
stylekart_engine/
│
├── main.py                   ← Entry point. Orchestrates all three layers.
│
├── src/
│   ├── reason_normalizer.py  ← Layer 1: fuzzy keyword classification
│   ├── sku_resolver.py       ← Layer 2: unmapped SKU resolution
│   └── rule_engine.py        ← Layer 3: policy rules + recommendations
│
├── data/
│   └── StyleKart_Master_Data.xlsx
│
└── output/                   ← Generated on first run
    ├── dashboard.html
    ├── dashboard_data.json
    └── returns_enriched.csv
```

---

## Design decisions

### Why fuzzy keyword matching instead of a classification model?

The problem has a well-defined, stable output space (six categories) and
the input vocabulary — while inconsistent — is not large. The full dataset
has 27 unique reason strings across 1,800 records.

A trained classifier or LLM would add inference latency, a model artifact
to version and maintain, and non-deterministic output. None of those costs
buy anything here. The same problem is solved better by:

1. **Determinism** — same input always produces the same output and
   confidence score. Critical when every classification feeds a rule
   engine that triggers real business actions (delist, quality audit,
   pricing review).

2. **Auditability** — every result carries the matched keyword and
   score. A human reviewer can verify any classification in seconds
   without understanding ML.

3. **Transparency** — when the matcher is wrong, it's obviously wrong
   and easy to fix (add a keyword). When a model is wrong, it fails
   silently with high confidence.

The 33 `NEEDS_REVIEW` records in this dataset are all empty strings —
a data collection gap, not a matching failure. The classifier itself
achieves 100% recall on the non-empty inputs.

### Why `token_set_ratio` and not `partial_ratio` or `ratio`?

`token_set_ratio` tokenises both strings, sorts the tokens, and matches
the intersection. This handles the two main variation patterns in this
data:

- **Word order** — `"size issue pls refund"` and `"size issue"` score 100
  because the intersection ("size issue") matches perfectly, regardless
  of the trailing words.
- **Platform code normalisation** — Myntra's `SIZE_ISSUE` becomes
  `"size issue"` after lowercasing and underscore replacement, then
  scores 100 against the `"size issue"` keyword.

`partial_ratio` would over-match (short keywords match inside unrelated
longer strings). Plain `ratio` would under-match on word-order variations.

### Why a rule engine instead of a threshold-based script?

Two reasons:

**Operability** — thresholds and rules are constants at the top of
`rule_engine.py`. Arjun can change `HIGH_RETURN_RATE = 0.30` to `0.25`
without touching logic. A flat script embeds those decisions invisibly
inside conditions.

**Traceability** — every fired rule produces an `Action` with a `rule_id`,
`severity`, `action_type`, `description`, and `reasoning` field. The
dashboard can show exactly why a product was flagged. When Priya asks
"why is this being delisted?", the answer is in the data, not in someone's
memory of what the script does.

This maps directly to how production policy systems work: rules are data,
not code. The next step would be moving the `RULES` list to a config file
or database so they can be versioned and A/B tested without a deploy.

### Return rate estimation

The dataset has return counts per product but not order counts. Without
a per-product sales denominator, exact return rates are not calculable.

The estimation heuristic used:

```
rate = returns / (returns + 15)
```

Where 15 is the assumed minimum sales per return observed. This gives a
distribution that differentiates products — a product with 1 return gets
~6%, a product with 10 returns gets ~40% — while avoiding the failure
mode of the naive `returns / (returns * 2)` formula which collapses
everything to ~50%.

Three products have confirmed rates from Deepa's analysis (email thread,
17 Mar 2026) and bypass the heuristic: Zari Silk Dupatta (52%), Cotton
Palazzo Set (44%), Indigo Kurta Set (12%). These are used as-is.

The limitation is documented in the code. The fix in production is a
join between `Returns_Feb` and a per-product orders table.

---

## Rule reference

| Rule | Trigger | Severity | Action type |
|------|---------|----------|-------------|
| R1a | Return rate ≥ 45% | URGENT | DELIST_REVIEW |
| R1b | Return rate ≥ 30% | HIGH | DELIST_REVIEW |
| R2  | SIZE_MISMATCH > 40% of returns + no size chart | HIGH | FIX_LISTING |
| R3  | PRODUCT_MISMATCH > 40% of returns | HIGH | FIX_LISTING |
| R4  | Non-sellable returns > 30% | HIGH | QUALITY_AUDIT |
| R5  | Effective margin/unit ≤ 0 after commission + return costs | URGENT | PRICING_REVIEW |
| R6  | BUYER_REMORSE > 25% of returns | MEDIUM | PRICING_REVIEW |

All thresholds are named constants at the top of `src/rule_engine.py`.

Margin calculation uses Myntra's updated 28% commission rate (changed
from 25% in Feb 2026, flagged by Deepa) plus Rohit's return processing
cost estimate of ₹80–120/unit (midpoint: ₹100).

---

## Output files

| File | Contents |
|------|----------|
| `output/dashboard.html` | Interactive dashboard — KPIs, reason breakdown, sortable product table with per-product action drill-down |
| `output/dashboard_data.json` | Structured JSON powering the dashboard. Regenerated each run. |
| `output/returns_enriched.csv` | Original 1,800-row returns dataset enriched with `canonical_reason`, `reason_confidence`, `matched_keyword`. PII stripped before write. |

---
