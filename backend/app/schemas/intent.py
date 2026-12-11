from __future__ import annotations

from enum import StrEnum


class ChurnIntent(StrEnum):
    """Classified intent for a churn-rescue session."""

    OFFER_PAUSE = "OFFER_PAUSE"
    OFFER_DISCOUNT = "OFFER_DISCOUNT"
    OFFER_DOWNSELL = "OFFER_DOWNSELL"
    OFFER_TRIAL_EXTENSION = "OFFER_TRIAL_EXTENSION"
    PROCESS_CANCEL = "PROCESS_CANCEL"


class ChurnReason(StrEnum):
    """Factual subscriber churn reason classified independently of offer policy."""

    TEMPORARY_BREAK = "TEMPORARY_BREAK"
    LOW_USAGE = "LOW_USAGE"
    PRICE_OBJECTION = "PRICE_OBJECTION"
    SETUP_BLOCKER = "SETUP_BLOCKER"
    HARD_CANCEL = "HARD_CANCEL"
    AMBIGUOUS = "AMBIGUOUS"
