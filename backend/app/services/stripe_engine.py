"""Stripe action execution engine.

This module will implement:
- Subscription pause (Pause Collection) — max 3 months
- Coupon creation and application for discount offers
- Subscription cancellation
- Retry logic with exponential backoff
- Fallback to PROCESS_CANCEL on persistent Stripe errors
"""

from __future__ import annotations
