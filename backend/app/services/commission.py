"""Commission attribution and Stripe webhook ledger service (Phase 4C)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from app.models.commission import CommissionLedger, SavedAttribution

logger = structlog.get_logger(__name__)

VERIFIED_SAVE_OUTCOMES: frozenset[str] = frozenset(
    {"PAUSED", "DISCOUNTED", "DOWNGRADED", "TRIAL_EXTENDED"}
)
DEFAULT_COMMISSION_RATE_BPS = 1000  # 10.00%
DEFAULT_CYCLES_TOTAL = 3

WebhookActionTaken = Literal[
    "recorded",
    "deferred_zero_invoice",
    "duplicate_ignored",
    "marked_churned",
    "ignored",
]


def _utc_now() -> datetime:
    return datetime.now(tz=timezone.utc)


def calculate_commission_cents(
    invoice_paid_cents: int,
    rate_bps: int = DEFAULT_COMMISSION_RATE_BPS,
) -> int:
    """Compute exact integer-cent commission using Decimal ROUND_HALF_UP math."""
    if invoice_paid_cents < 0 or rate_bps < 0:
        raise ValueError("invoice_paid_cents and rate_bps must be non-negative")
    raw_cents = (Decimal(invoice_paid_cents) * Decimal(rate_bps)) / Decimal(10000)
    return int(raw_cents.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _to_mapping(obj: Any) -> Mapping[str, Any]:
    """Convert StripeObject or custom mapping-like objects into a plain dict cleanly."""
    if hasattr(obj, "to_dict_recursive"):
        converted = obj.to_dict_recursive()
        if isinstance(converted, Mapping):
            return converted
    if isinstance(obj, Mapping):
        return obj
    if hasattr(obj, "to_dict"):
        converted = obj.to_dict()
        if isinstance(converted, Mapping):
            return converted
    return {}


def _extract_id_or_str(value: object) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    if hasattr(value, "to_dict_recursive") or isinstance(value, Mapping):
        mapping = _to_mapping(value)
        inner = mapping.get("id")
        if isinstance(inner, str):
            cleaned = inner.strip()
            return cleaned or None
    return None


def extract_subscription_id_from_invoice(invoice_obj: Mapping[str, Any]) -> str | None:
    """Extract subscription ID from top-level Stripe field or API 2025+ nested parent fields."""
    invoice_map = _to_mapping(invoice_obj)
    top_level = _extract_id_or_str(invoice_map.get("subscription"))
    if top_level:
        return top_level

    parent = _to_mapping(invoice_map.get("parent"))
    if parent:
        sub_details = _to_mapping(parent.get("subscription_details"))
        if sub_details:
            nested = _extract_id_or_str(sub_details.get("subscription"))
            if nested:
                return nested

    lines = _to_mapping(invoice_map.get("lines"))
    if lines:
        line_data = lines.get("data")
        if isinstance(line_data, list):
            for line in line_data:
                line_map = _to_mapping(line)
                if not line_map:
                    continue
                line_parent = _to_mapping(line_map.get("parent"))
                item_details = _to_mapping(line_parent.get("subscription_item_details"))
                if item_details:
                    from_line = _extract_id_or_str(item_details.get("subscription"))
                    if from_line:
                        return from_line

    return None


async def create_saved_attribution(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    churn_session_id: UUID,
    stripe_customer_id: str,
    stripe_subscription_id: str,
    saved_outcome: str,
    session_status: str,
) -> SavedAttribution | None:
    """Create an ACTIVE SavedAttribution strictly on COMPLETED verified saves.

    Supersedes any existing ACTIVE attribution for the same stripe_subscription_id.
    Caller owns transaction commit so session resolution + attribution remain atomic.
    """
    if (
        session_status != "COMPLETED"
        or saved_outcome not in VERIFIED_SAVE_OUTCOMES
        or not stripe_subscription_id
    ):
        return None

    now = _utc_now()
    existing_result = await db.execute(
        select(SavedAttribution).where(
            SavedAttribution.tenant_id == tenant_id,
            SavedAttribution.stripe_subscription_id == stripe_subscription_id,
            SavedAttribution.status == "ACTIVE",
        )
    )
    prior_active = existing_result.scalars().all()
    for prior in prior_active:
        prior.status = "SUPERSEDED"
        prior.updated_at = now
        logger.info(
            "saved_attribution_superseded",
            superseded_attribution_id=str(prior.id),
            stripe_subscription_id=stripe_subscription_id,
            new_churn_session_id=str(churn_session_id),
        )

    attribution = SavedAttribution(
        tenant_id=tenant_id,
        churn_session_id=churn_session_id,
        stripe_customer_id=stripe_customer_id,
        stripe_subscription_id=stripe_subscription_id,
        saved_outcome=saved_outcome,
        commission_rate_bps=DEFAULT_COMMISSION_RATE_BPS,
        cycles_total=DEFAULT_CYCLES_TOTAL,
        cycles_billed=0,
        status="ACTIVE",
        created_at=now,
        updated_at=now,
    )
    db.add(attribution)
    logger.info(
        "saved_attribution_created",
        tenant_id=str(tenant_id),
        churn_session_id=str(churn_session_id),
        stripe_subscription_id=stripe_subscription_id,
        saved_outcome=saved_outcome,
        cycles_total=DEFAULT_CYCLES_TOTAL,
        commission_rate_bps=DEFAULT_COMMISSION_RATE_BPS,
    )
    return attribution


async def process_invoice_payment_succeeded(
    db: AsyncSession,
    *,
    event_id: str,
    invoice_obj: Mapping[str, Any],
    tenant_id: UUID | None = None,
) -> tuple[WebhookActionTaken, bool, int | None]:
    """Process invoice.payment_succeeded for 3-cycle 10% commission attribution."""
    invoice_map = _to_mapping(invoice_obj)
    stripe_invoice_id = str(invoice_map.get("id") or "").strip()
    raw_amount_paid = invoice_map.get("amount_paid")
    amount_paid = int(raw_amount_paid) if raw_amount_paid is not None else 0
    currency = str(invoice_map.get("currency") or "usd").strip().lower() or "usd"
    stripe_subscription_id = extract_subscription_id_from_invoice(invoice_map)

    dup_clauses = [CommissionLedger.stripe_event_id == event_id]
    if stripe_invoice_id:
        dup_clauses.append(CommissionLedger.stripe_invoice_id == stripe_invoice_id)

    dup_result = await db.execute(
        select(CommissionLedger).where(or_(*dup_clauses)).limit(1)
    )
    if dup_result.scalars().first() is not None:
        logger.info(
            "commission_duplicate_ignored",
            stripe_event_id=event_id,
            stripe_invoice_id=stripe_invoice_id or None,
        )
        return "duplicate_ignored", True, None

    if amount_paid <= 0:
        logger.info(
            "commission_zero_invoice_deferred",
            stripe_event_id=event_id,
            stripe_invoice_id=stripe_invoice_id or None,
            stripe_subscription_id=stripe_subscription_id,
            amount_paid=amount_paid,
        )
        return "deferred_zero_invoice", False, None

    if not stripe_subscription_id or not stripe_invoice_id:
        logger.info(
            "commission_invoice_missing_identifiers",
            stripe_event_id=event_id,
            has_invoice_id=bool(stripe_invoice_id),
            has_subscription_id=bool(stripe_subscription_id),
        )
        return "ignored", False, None

    attr_clauses = [
        SavedAttribution.stripe_subscription_id == stripe_subscription_id,
        SavedAttribution.status == "ACTIVE",
        SavedAttribution.cycles_billed < SavedAttribution.cycles_total,
    ]
    if tenant_id is not None:
        attr_clauses.append(SavedAttribution.tenant_id == tenant_id)

    attr_result = await db.execute(
        select(SavedAttribution)
        .where(*attr_clauses)
        .order_by(SavedAttribution.created_at.desc())
        .limit(1)
    )
    attribution = attr_result.scalars().first()
    if attribution is None:
        logger.info(
            "commission_no_active_attribution",
            stripe_event_id=event_id,
            stripe_subscription_id=stripe_subscription_id,
        )
        return "ignored", False, None

    now = _utc_now()
    attribution.cycles_billed += 1
    attribution.updated_at = now
    if attribution.cycles_billed >= attribution.cycles_total:
        attribution.status = "COMPLETED"

    commission_due_cents = calculate_commission_cents(
        amount_paid, attribution.commission_rate_bps
    )

    ledger_entry = CommissionLedger(
        attribution_id=attribution.id,
        tenant_id=attribution.tenant_id,
        stripe_subscription_id=stripe_subscription_id,
        stripe_event_id=event_id,
        stripe_invoice_id=stripe_invoice_id,
        currency=currency,
        invoice_paid_cents=amount_paid,
        commission_rate_bps=attribution.commission_rate_bps,
        commission_due_cents=commission_due_cents,
        cycle_number=attribution.cycles_billed,
        created_at=now,
    )
    db.add(ledger_entry)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        logger.warning(
            "commission_integrity_duplicate",
            stripe_event_id=event_id,
            stripe_invoice_id=stripe_invoice_id,
        )
        return "duplicate_ignored", True, None

    logger.info(
        "commission_recorded",
        attribution_id=str(attribution.id),
        tenant_id=str(attribution.tenant_id),
        stripe_event_id=event_id,
        stripe_invoice_id=stripe_invoice_id,
        stripe_subscription_id=stripe_subscription_id,
        invoice_paid_cents=amount_paid,
        commission_due_cents=commission_due_cents,
        cycle_number=attribution.cycles_billed,
        attribution_status=attribution.status,
    )
    return "recorded", False, commission_due_cents


async def process_subscription_deleted(
    db: AsyncSession,
    *,
    subscription_id: str,
    tenant_id: UUID | None = None,
) -> Literal["marked_churned", "ignored"]:
    """Mark any ACTIVE attribution for a deleted Stripe subscription as CHURNED."""
    cleaned_sub_id = subscription_id.strip()
    if not cleaned_sub_id:
        return "ignored"

    clauses = [
        SavedAttribution.stripe_subscription_id == cleaned_sub_id,
        SavedAttribution.status == "ACTIVE",
    ]
    if tenant_id is not None:
        clauses.append(SavedAttribution.tenant_id == tenant_id)

    result = await db.execute(
        select(SavedAttribution).where(*clauses)
    )
    active_attributions = result.scalars().all()
    if not active_attributions:
        return "ignored"

    now = _utc_now()
    for attribution in active_attributions:
        attribution.status = "CHURNED"
        attribution.updated_at = now
        logger.info(
            "saved_attribution_marked_churned",
            attribution_id=str(attribution.id),
            stripe_subscription_id=cleaned_sub_id,
        )

    await db.commit()
    return "marked_churned"
