from __future__ import annotations

from enum import StrEnum


class ChurnIntent(StrEnum):
    """Classified intent for a churn-rescue session."""

    OFFER_PAUSE = "OFFER_PAUSE"
    OFFER_DISCOUNT = "OFFER_DISCOUNT"
    PROCESS_CANCEL = "PROCESS_CANCEL"
