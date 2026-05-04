"""
Layer 3: Policy Rule Engine that applies configurable business rules to per-product return analytics
and emits structured, prioritized recommendations with reasoning.

Rules implemented:
  R1 — High return rate → delist review
  R2 — Dominant SIZE_MISMATCH + no size chart → fix listing
  R3 — Dominant PRODUCT_MISMATCH → fix images / description
  R4 — High non-sellable return rate → quality audit
  R5 — Negative effective margin after returns → pricing review
  R6 — High BUYER_REMORSE rate → demand / pricing signal
"""

import logging
from dataclasses import dataclass, field
from typing import Optional
import pandas as pd

logger = logging.getLogger(__name__)

HIGH_RETURN_RATE       = 0.30   # 30%+ → flag
CRITICAL_RETURN_RATE   = 0.45   # 45%+ → urgent
DOMINANT_REASON_SHARE  = 0.40   # if one reason > 40% of returns → actionable
NON_SELLABLE_THRESHOLD = 0.30   # 30%+ non-sellable returns → quality audit
BUYER_REMORSE_THRESHOLD = 0.25   # 25%+ changed mind → demand signal

MYNTRA_COMMISSION = 0.28        # updated to 28% per Deepa's note
MYNTRA_PLATFORM_FEE = 30        # Rs per order
RETURN_PROCESSING_COST = 100    # Rs per return (midpoint of Rohit's 80-120 estimate)


@dataclass
class Action:
    rule_id: str
    severity: str          # "URGENT" | "HIGH" | "MEDIUM"
    action_type: str       # "DELIST_REVIEW" | "FIX_LISTING" | "QUALITY_AUDIT" | "PRICING_REVIEW"
    description: str       # human-readable recommendation
    reasoning: str         # why this rule fired (for audit trail)


@dataclass
class ProductAnalysis:
    sk_code: str
    product_name: str
    total_returns: int
    return_rate: float
    dominant_reason: Optional[str]
    dominant_reason_share: float
    non_sellable_rate: float
    total_refund_amount: float
    has_size_chart: bool
    cost_price: Optional[float]
    selling_price: Optional[float]
    actions: list[Action] = field(default_factory=list)

    @property
    def effective_margin_per_unit(self) -> Optional[float]:
        if self.selling_price is None or self.cost_price is None:
            return None
        revenue_after_commission = self.selling_price * (1 - MYNTRA_COMMISSION) - MYNTRA_PLATFORM_FEE
        return_cost_per_unit_sold = self.return_rate * RETURN_PROCESSING_COST
        return revenue_after_commission - self.cost_price - return_cost_per_unit_sold

def rule_high_return_rate(pa: ProductAnalysis) -> list[Action]:
    if pa.return_rate >= CRITICAL_RETURN_RATE:
        return [Action(
            rule_id="R1a",
            severity="URGENT",
            action_type="DELIST_REVIEW",
            description=f"Immediately review {pa.product_name} for delisting or listing fix.",
            reasoning=(
                f"Return rate {pa.return_rate:.0%} exceeds critical threshold "
                f"({CRITICAL_RETURN_RATE:.0%}). At this rate, the product may be "
                f"destroying brand trust faster than it generates revenue."
            ),
        )]
    elif pa.return_rate >= HIGH_RETURN_RATE:
        return [Action(
            rule_id="R1b",
            severity="HIGH",
            action_type="DELIST_REVIEW",
            description=f"Flag {pa.product_name} for return rate review.",
            reasoning=(
                f"Return rate {pa.return_rate:.0%} exceeds high threshold "
                f"({HIGH_RETURN_RATE:.0%}). Needs investigation before next restock."
            ),
        )]
    return []


def rule_size_issue_no_chart(pa: ProductAnalysis) -> list[Action]:
    if (
        pa.dominant_reason == "SIZE_MISMATCH"
        and pa.dominant_reason_share >= DOMINANT_REASON_SHARE
        and not pa.has_size_chart
    ):
        return [Action(
            rule_id="R2",
            severity="HIGH",
            action_type="FIX_LISTING",
            description=(
                f"Add detailed size chart and measurements to {pa.product_name} listing."
            ),
            reasoning=(
                f"{pa.dominant_reason_share:.0%} of returns cite SIZE_MISMATCH and "
                f"the listing has no size chart. This is a fixable listing gap — "
                f"adding a size chart directly addresses the stated return reason."
            ),
        )]
    return []


def rule_not_as_shown(pa: ProductAnalysis) -> list[Action]:
    if (
        pa.dominant_reason == "PRODUCT_MISMATCH"
        and pa.dominant_reason_share >= DOMINANT_REASON_SHARE
    ):
        return [Action(
            rule_id="R3",
            severity="HIGH",
            action_type="FIX_LISTING",
            description=(
                f"Rewrite description and replace images for {pa.product_name}."
            ),
            reasoning=(
                f"{pa.dominant_reason_share:.0%} of returns cite PRODUCT_MISMATCH / "
                f"doesn't match description. Imagery or description is misleading buyers."
            ),
        )]
    return []


def rule_non_sellable_returns(pa: ProductAnalysis) -> list[Action]:
    if pa.non_sellable_rate >= NON_SELLABLE_THRESHOLD:
        return [Action(
            rule_id="R4",
            severity="HIGH",
            action_type="QUALITY_AUDIT",
            description=f"Trigger quality audit for {pa.product_name}.",
            reasoning=(
                f"{pa.non_sellable_rate:.0%} of returns come back non-sellable "
                f"(damaged / stained). Each non-sellable return is a full write-off. "
                f"Suggests either a quality or packaging problem."
            ),
        )]
    return []


def rule_negative_margin(pa: ProductAnalysis) -> list[Action]:
    margin = pa.effective_margin_per_unit
    if margin is not None and margin <= 0:
        return [Action(
            rule_id="R5",
            severity="URGENT",
            action_type="PRICING_REVIEW",
            description=(
                f"Immediately review pricing or delist {pa.product_name} from Myntra."
            ),
            reasoning=(
                f"Effective margin after {MYNTRA_COMMISSION:.0%} Myntra commission + "
                f"return processing costs = Rs {margin:.0f}/unit. "
                f"Product is margin-negative at current return rate and pricing."
            ),
        )]
    return []


def rule_changed_mind_signal(pa: ProductAnalysis) -> list[Action]:
    if (
        pa.dominant_reason == "BUYER_REMORSE"
        and pa.dominant_reason_share >= BUYER_REMORSE_THRESHOLD
    ):
        return [Action(
            rule_id="R6",
            severity="MEDIUM",
            action_type="PRICING_REVIEW",
            description=f"Review pricing / demand fit for {pa.product_name}.",
            reasoning=(
                f"{pa.dominant_reason_share:.0%} of returns are BUYER_REMORSE — "
                f"impulse buys that didn't stick. Could indicate over-discounting "
                f"attracting low-intent buyers, or price point mismatch."
            ),
        )]
    return []


RULES = [
    rule_high_return_rate,
    rule_negative_margin,
    rule_size_issue_no_chart,
    rule_not_as_shown,
    rule_non_sellable_returns,
    rule_changed_mind_signal,
]


def evaluate_product(pa: ProductAnalysis) -> ProductAnalysis:
    for rule in RULES:
        pa.actions.extend(rule(pa))
    return pa


def build_product_analyses(
    returns_df: pd.DataFrame,
    product_master: pd.DataFrame,
    normalized_reasons: list,
) -> list[ProductAnalysis]:
    # Attach normalized reasons to returns
    returns_df = returns_df.copy()
    returns_df["canonical_reason"] = [r.canonical_reason for r in normalized_reasons]
    returns_df["needs_review"] = [r.needs_review for r in normalized_reasons]


    master_unique = product_master.drop_duplicates(subset="SK_Code", keep="last")
    master_lookup = master_unique.set_index("SK_Code").to_dict("index")

    returns_per_product = returns_df.groupby("SK_Code")

    analyses = []
    for sk_code, group in returns_per_product:
        if pd.isna(sk_code) or str(sk_code).strip() in ("", "nan"):
            continue

        master_row = master_lookup.get(sk_code, {})
        product_name = master_row.get("Product Name", group["Product Name"].iloc[0])

        total_returns = len(group)
        non_sellable = (group["Return Condition"] == "Non-sellable").sum()
        non_sellable_rate = non_sellable / total_returns if total_returns > 0 else 0

        reason_counts = group["canonical_reason"].value_counts()
        dominant_reason = reason_counts.index[0] if len(reason_counts) > 0 else None
        dominant_share = reason_counts.iloc[0] / total_returns if len(reason_counts) > 0 else 0

        total_refund = pd.to_numeric(group["Refund Amount (Rs)"], errors="coerce").sum()

        # Estimate return rate: returns / (returns + estimated_sales)
        #
        # We don't have per-product order counts in this dataset.
        # Formula: rate = returns / (returns + ASSUMED_SALES_MULTIPLE)
        #   ASSUMED_SALES_MULTIPLE=15 means "assume ~15 sales per return seen"
        #   → 1 return = 6% rate, 5 returns = 25% rate, 10 returns = 40% rate
        #   This is directionally correct but imprecise.
        #   Accurate rates need Sales_Dashboard joined with per-product order counts.
        ASSUMED_SALES_MULTIPLE = 15
        estimated_return_rate = min(
            total_returns / (total_returns + ASSUMED_SALES_MULTIPLE),
            0.60,
        )

        # Override with confirmed rates from Deepa's Feb analysis (email thread)
        known_rates = {
            "SK-ZSD-001": 0.52,  # Zari Silk Dupatta  — Deepa: "52% return rate"
            "SK-CPS-003": 0.44,  # Cotton Palazzo Set — Deepa: "44%"
            "SK-KUR-001": 0.12,  # Indigo Kurta Set   — Deepa: "12%, our best seller"
        }
        return_rate = known_rates.get(sk_code, estimated_return_rate)

        has_size_chart = str(master_row.get("Size Chart Available", "No")).strip() == "Yes"

        cost_price_raw = master_row.get("Cost Price (Rs)")
        selling_price_raw = master_row.get("Selling Price (Rs)")

        # Excel blanks can arrive as empty string OR NaN — normalise both
        cost_price = float(cost_price_raw) if pd.notna(cost_price_raw) and str(cost_price_raw).strip() not in ("", "nan") else None
        selling_price = float(selling_price_raw) if pd.notna(selling_price_raw) and str(selling_price_raw).strip() not in ("", "nan") else None

        if cost_price is None or selling_price is None:
            logger.warning(
                "SKU %s (%s): missing cost/selling price — R5 margin rule will not fire.",
                sk_code, product_name,
            )

        pa = ProductAnalysis(
            sk_code=sk_code,
            product_name=product_name,
            total_returns=total_returns,
            return_rate=return_rate,
            dominant_reason=dominant_reason,
            dominant_reason_share=dominant_share,
            non_sellable_rate=non_sellable_rate,
            total_refund_amount=total_refund,
            has_size_chart=has_size_chart,
            cost_price=float(cost_price) if pd.notna(cost_price) else None,
            selling_price=float(selling_price) if pd.notna(selling_price) else None,
        )

        evaluate_product(pa)
        analyses.append(pa)

    # Sort: most urgent first, then by total returns
    severity_order = {"URGENT": 0, "HIGH": 1, "MEDIUM": 2}
    analyses.sort(
        key=lambda x: (
            min((severity_order.get(a.severity, 3) for a in x.actions), default=9),
            -x.total_returns,
        )
    )
    return analyses