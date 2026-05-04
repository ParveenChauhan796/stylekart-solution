"""
Layer 2: SKU Resolver
----------------------
Resolves the ~218 Myntra returns whose SK_Code is blank by fuzzy-matching
the Product Name in the returns data against the Product Master.

Resolution strategy:
  1. Exact match on product name (fast path)
  2. Fuzzy match on product name using token_sort_ratio
     (handles "Indigo Kurta Set" vs "Kurta Set Indigo" etc.)
  3. Records below RESOLVE_THRESHOLD are left unresolved and flagged
"""

import pandas as pd
from rapidfuzz import fuzz, process
from dataclasses import dataclass
from typing import Optional


RESOLVE_THRESHOLD = 75  # minimum score to accept a fuzzy match


@dataclass
class ResolvedReturn:
    order_id: str
    original_sk_code: Optional[str]
    resolved_sk_code: Optional[str]
    product_name_in_return: str
    matched_product_name: Optional[str]
    match_score: float
    resolution_method: str


def build_name_index(product_master: pd.DataFrame) -> dict[str, str]:
    index = {}
    for _, row in product_master.iterrows():
        name = str(row["Product Name"]).strip().lower()
        index[name] = row["SK_Code"]
    return index


def resolve_returns(
    returns_df: pd.DataFrame,
    product_master: pd.DataFrame,
) -> tuple[pd.DataFrame, dict]:
    name_index = build_name_index(product_master)
    master_names = list(name_index.keys())

    resolved_df = returns_df.copy()
    stats = {
        "total_returns": len(returns_df),
        "already_mapped": 0,
        "resolved_exact": 0,
        "resolved_fuzzy": 0,
        "unresolved": 0,
    }

    for idx, row in returns_df.iterrows():
        sk = row.get("SK_Code")
        has_sk = pd.notna(sk) and str(sk).strip() not in ("", "nan")

        if has_sk:
            stats["already_mapped"] += 1
            resolved_df.at[idx, "_resolution_method"] = "pre_mapped"
            resolved_df.at[idx, "_match_score"] = 100.0
            continue

        product_name = str(row.get("Product Name", "")).strip().lower()
        if not product_name:
            stats["unresolved"] += 1
            resolved_df.at[idx, "_resolution_method"] = "unresolved"
            resolved_df.at[idx, "_match_score"] = 0.0
            continue

        # Exact match
        if product_name in name_index:
            resolved_df.at[idx, "SK_Code"] = name_index[product_name]
            resolved_df.at[idx, "_resolution_method"] = "exact"
            resolved_df.at[idx, "_match_score"] = 100.0
            stats["resolved_exact"] += 1
            continue

        # Fuzzy match
        result = process.extractOne(
            product_name,
            master_names,
            scorer=fuzz.token_sort_ratio,
        )

        if result and result[1] >= RESOLVE_THRESHOLD:
            matched_name, score, _ = result
            resolved_df.at[idx, "SK_Code"] = name_index[matched_name]
            resolved_df.at[idx, "_resolution_method"] = "fuzzy"
            resolved_df.at[idx, "_match_score"] = round(score, 1)
            stats["resolved_fuzzy"] += 1
        else:
            stats["unresolved"] += 1
            resolved_df.at[idx, "_resolution_method"] = "unresolved"
            resolved_df.at[idx, "_match_score"] = round(result[1] if result else 0, 1)

    return resolved_df, stats