"""
Layer 1: Return Reason Normalizer that maps heterogeneous return reason text to a canonical taxonomy using fuzzy keyword matching.

The core problem this solves:
  Three platforms, three formats — Myntra sends structured codes
  (QUALITY_DEFECT, SIZE_ISSUE), Shopify sends sentence-case English
  ("Doesn't match description"), and Ajio sends raw customer text
  ("husband didn't like it", "stitching came off"). None of these
  map to each other, so cross-platform return analytics are impossible
  without normalisation.

Design decisions:
  1. Deterministic — same input always produces the same output.
  2. Auditable — every result carries the matched keyword and score,
  3. Taxonomy is e-commerce generic, not dataset-specific.
  4. Confidence-gated — records that don't reach MIN_CONFIDENCE
     are surfaced as NEEDS_REVIEW.
"""

from dataclasses import dataclass
from typing import Optional
from rapidfuzz import fuzz



CANONICAL_REASONS: dict[str, list[str]] = {
    "SIZE_MISMATCH": [
        "size too small", "size too large", "too tight", "too loose",
        "doesn't fit", "doesnt fit", "wrong size", "wrong size sent",
        "size mismatch", "size issue", "size problem", "size not right",
        "size incorrect", "size not as expected", "fits small", "fits large",
        "too big", "too small", "size chart wrong", "size pls refund",
        "incorrect measurements", "measurement issue",
    ],

    "PRODUCT_MISMATCH": [
        "not as shown", "not as described", "doesn't match description",
        "doesnt match description", "looks different from photo",
        "not same as picture", "different from website", "not what i expected",
        "misleading photos", "product looks different", "colour different",
        "color different", "color not matching", "colour not matching",
        "not as advertised", "didnt like the color", "color looks different",
        "shade different", "design different", "style different",
        "pattern different", "not matching website photo",
    ],

    "QUALITY_DEFECT": [
        "quality defect", "quality issue", "bad quality", "poor quality",
        "material is cheap", "fabric not good", "stitching came off",
        "stitching issue", "defective product", "defective product received",
        "damaged product", "torn", "broken", "manufacturing defect",
        "loose threads", "pilling", "fabric issue", "material issue",
        "colour faded after wash", "color faded after wash",
        "colour faded", "color faded", "fell apart", "stitching loose",
        "zipper broken", "button missing", "lining torn",
    ],

    "WRONG_ITEM": [
        "wrong product", "wrong item", "wrong item sent", "incorrect item",
        "received wrong product", "sent wrong", "different product received",
        "received different item", "not what i ordered", "completely different",
    ],

    "BUYER_REMORSE": [
        "changed mind", "no longer needed", "ordered by mistake",
        "dont want", "don't want", "husband didn't like it",
        "wife didn't like", "family didn't like", "impulse buy",
        "better price on myntra", "better price elsewhere", "found cheaper",
        "not needed anymore", "bought by mistake", "accidental order",
        "gifted elsewhere", "duplicate order", "ordered wrong",
        "delayed delivery dont want now", "delivery too late",
        "delayed delivery",
    ],

    "FULFILLMENT": [
        "damaged in transit", "damaged during delivery", "package damaged",
        "delivery damaged", "missing item", "incomplete order",
        "wrong address", "not delivered", "arrived damaged",
        "box damaged", "packaging damaged", "item missing from box",
        "partial delivery", "lost in transit",
    ],
}

VALID_CATEGORIES: list[str] = list(CANONICAL_REASONS.keys())

# Records scoring below this threshold are flagged NEEDS_REVIEW.
# 70 is chosen to accept minor typos and phrasing variations while
# rejecting genuinely ambiguous or empty inputs.
MIN_CONFIDENCE: int = 70


@dataclass
class ClassificationResult:
    original_reason: str
    canonical_reason: str           # one of VALID_CATEGORIES or "NEEDS_REVIEW"
    matched_keyword: Optional[str]  # the keyword that produced the best score
    confidence: float               # fuzzy match score, 0–100
    needs_review: bool              # True when confidence < MIN_CONFIDENCE

def _best_match(text: str) -> tuple[str, str, float]:
    """
    Uses token_set_ratio which handles:
      - word order differences ("size issue pls refund" vs "size issue")
      - partial matches ("stitching came off" vs "stitching")
      - platform code normalisation ("SIZE_ISSUE" → "size issue" after
        underscore replacement, then matched against "size issue" keyword)
    """
    # Normalise: lowercase, strip, replace underscores (handles Myntra codes)
    text_clean = text.lower().strip().replace("_", " ")

    best_reason  = "NEEDS_REVIEW"
    best_keyword = ""
    best_score   = 0.0

    for reason, keywords in CANONICAL_REASONS.items():
        for kw in keywords:
            score = fuzz.token_set_ratio(text_clean, kw)
            if score > best_score:
                best_score   = score
                best_reason  = reason
                best_keyword = kw

    return best_reason, best_keyword, best_score


def classify(raw_reason: str) -> ClassificationResult:
    if not raw_reason or str(raw_reason).strip().lower() in ("nan", "none", ""):
        return ClassificationResult(
            original_reason=raw_reason,
            canonical_reason="NEEDS_REVIEW",
            matched_keyword=None,
            confidence=0.0,
            needs_review=True,
        )

    canonical, keyword, score = _best_match(str(raw_reason))

    if score < MIN_CONFIDENCE:
        canonical = "NEEDS_REVIEW"

    return ClassificationResult(
        original_reason=raw_reason,
        canonical_reason=canonical,
        matched_keyword=keyword if score >= MIN_CONFIDENCE else None,
        confidence=round(score, 1),
        needs_review=(score < MIN_CONFIDENCE),
    )


def classify_batch(reasons: list[str]) -> list[ClassificationResult]:
    return [classify(r) for r in reasons]