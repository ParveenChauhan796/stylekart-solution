"""
StyleKart Returns Intelligence Engine
======================================
Orchestrator that runs all 3 layers in sequence and produces the final report.

Usage:
    python main.py

Output:
    - Console summary
    - output/returns_report.txt  — human-readable report for the team
    - output/returns_enriched.csv — full enriched returns dataset
    - output/dashboard_data.json — data for the HTML dashboard
    - output/dashboard.html — open in browser to view dashboard
"""

import sys
import os
import json
import pandas as pd
from datetime import datetime
from collections import Counter

sys.path.insert(0, os.path.dirname(__file__))
from src.reason_normalizer import classify_batch
from src.sku_resolver import resolve_returns
from src.rule_engine import build_product_analyses

DATA_PATH = "data/StyleKart_Master_Data.xlsx"
OUTPUT_DIR = "output"


def load_data():
    print("📂  Loading data...")
    returns_df = pd.read_excel(DATA_PATH, sheet_name="Returns_Feb")
    product_df = pd.read_excel(DATA_PATH, sheet_name="Product_Master")
    inventory_df = pd.read_excel(DATA_PATH, sheet_name="Inventory_Live")

    for col in ["Warehouse (Physical)", "Shopify Count", "Myntra Count", "Ajio Count"]:
        inventory_df[col] = pd.to_numeric(inventory_df[col], errors="coerce")

    print(f"   ✓ Returns: {len(returns_df)} records")
    print(f"   ✓ Products: {len(product_df)} in master catalog")
    print(f"   ✓ Inventory: {len(inventory_df)} SKUs tracked")
    return returns_df, product_df, inventory_df


def run_layer1(returns_df):
    print("\n🔍  Layer 1 — Normalizing return reasons...")
    reasons = returns_df["Return Reason"].fillna("").tolist()
    results = classify_batch(reasons)

    classified = sum(1 for r in results if not r.needs_review)
    avg_confidence = sum(r.confidence for r in results if not r.needs_review) / max(classified, 1)

    print(f"   ✓ Classified: {classified} ({classified/len(results):.0%})")
    print(f"   ✓ Average confidence: {avg_confidence:.1f}/100")

    dist = Counter(r.canonical_reason for r in results)
    print(f"   Reason distribution:")
    for reason, count in dist.most_common():
        note = '  ← send to LLM batch' if reason == 'NEEDS_REVIEW' else ''
        print(f"     {reason:<25} {count:>4}  ({count/len(results):.0%}){note}")

    return results


def run_layer2(returns_df, product_df):
    print("\n🔗  Layer 2 — Resolving unmapped SKUs...")
    enriched_df, stats = resolve_returns(returns_df, product_df)
    print(f"   Already mapped:    {stats['already_mapped']}")
    print(f"   Resolved (exact):  {stats['resolved_exact']}")
    print(f"   Resolved (fuzzy):  {stats['resolved_fuzzy']}")
    print(f"   Still unresolved:  {stats['unresolved']}")
    total_resolved = stats['resolved_exact'] + stats['resolved_fuzzy']
    total = stats['already_mapped'] + total_resolved + stats['unresolved']
    coverage = (stats['already_mapped'] + total_resolved) / max(total, 1)
    print(f"   ✓ SKU coverage: {coverage:.0%} of all returns now traceable")
    return enriched_df, stats


def run_layer3(enriched_df, product_df, normalized_reasons):
    print("\n⚙️   Layer 3 — Running policy rule engine...")
    analyses = build_product_analyses(enriched_df, product_df, normalized_reasons)

    urgent = sum(1 for a in analyses if any(x.severity == "URGENT" for x in a.actions))
    high   = sum(1 for a in analyses if any(x.severity == "HIGH" for x in a.actions) and not any(x.severity == "URGENT" for x in a.actions))
    no_action = sum(1 for a in analyses if not a.actions)

    print(f"   🔴 URGENT actions: {urgent} products")
    print(f"   🟠 HIGH actions:   {high} products")
    print(f"   ✅ No action:      {no_action} products")
    return analyses


def write_enriched_csv(enriched_df, normalized_reasons):
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    enriched_df = enriched_df.copy()
    enriched_df["canonical_reason"] = [r.canonical_reason for r in normalized_reasons]
    enriched_df["reason_confidence"] = [r.confidence for r in normalized_reasons]
    enriched_df["needs_llm_review"] = [r.needs_review for r in normalized_reasons]
    csv_path = os.path.join(OUTPUT_DIR, "returns_enriched.csv")
    pii_cols = ["Customer Name", "Customer Phone"]
    enriched_df.drop(columns=[c for c in pii_cols if c in enriched_df.columns], inplace=True)
    enriched_df.to_csv(csv_path, index=False)
    return csv_path


def write_dashboard_json(analyses, normalized_reasons, layer2_stats, returns_df, inventory_df):
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    reason_dist = Counter(r.canonical_reason for r in normalized_reasons)
    total_refunds = pd.to_numeric(returns_df["Refund Amount (Rs)"], errors="coerce").sum()
    non_sellable = int((returns_df["Return Condition"] == "Non-sellable").sum())
    oversell_count = int(
        (inventory_df[["Shopify Count", "Myntra Count", "Ajio Count"]].max(axis=1)
         > inventory_df["Warehouse (Physical)"]).sum()
    )

    products = []
    for pa in analyses:
        products.append({
            "sk_code": pa.sk_code,
            "name": pa.product_name,
            "returns": pa.total_returns,
            "return_rate": round(pa.return_rate * 100, 1),
            "dominant_reason": pa.dominant_reason or "UNKNOWN",
            "dominant_share": round(pa.dominant_reason_share * 100, 1),
            "non_sellable_rate": round(pa.non_sellable_rate * 100, 1),
            "refunds": round(pa.total_refund_amount, 0),
            "has_size_chart": pa.has_size_chart,
            "margin": round(pa.effective_margin_per_unit, 0) if pa.effective_margin_per_unit is not None else None,
            "actions": [
                {"rule": a.rule_id, "severity": a.severity, "type": a.action_type,
                 "desc": a.description, "reason": a.reasoning}
                for a in pa.actions
            ],
        })

    data = {
        "generated": datetime.now().strftime("%d %b %Y %H:%M"),
        "summary": {
            "total_returns": len(returns_df),
            "total_refunds": int(total_refunds),
            "non_sellable": non_sellable,
            "oversell_risk": oversell_count,
            "total_skus": len(inventory_df),
            "urgent_products": sum(1 for a in analyses if any(x.severity == "URGENT" for x in a.actions)),
            "high_products": sum(1 for a in analyses if any(x.severity == "HIGH" for x in a.actions)
                                  and not any(x.severity == "URGENT" for x in a.actions)),
            "sku_resolved": layer2_stats["resolved_exact"] + layer2_stats["resolved_fuzzy"],
        },
        "reason_dist": dict(reason_dist.most_common()),
        "products": products,
    }

    json_path = os.path.join(OUTPUT_DIR, "dashboard_data.json")
    with open(json_path, "w") as f:
        json.dump(data, f, indent=2)
    return json_path


def main():
    print("\n" + "=" * 70)
    print("  STYLEKART RETURNS INTELLIGENCE ENGINE")
    print("=" * 70)

    returns_df, product_df, inventory_df = load_data()
    normalized_reasons = run_layer1(returns_df)
    enriched_df, layer2_stats = run_layer2(returns_df, product_df)
    analyses = run_layer3(enriched_df, product_df, normalized_reasons)

    print("\n📄  Writing outputs...")
    csv_path = write_enriched_csv(enriched_df, normalized_reasons)
    json_path = write_dashboard_json(analyses, normalized_reasons, layer2_stats, returns_df, inventory_df)

    print(f"\n✅  Done.")
    print(f"   Dataset        → {csv_path}")
    print(f"   Dashboard data → {json_path}")
    print(f"\n   👉  Open output/dashboard.html in your browser to view the dashboard.")


if __name__ == "__main__":
    main()