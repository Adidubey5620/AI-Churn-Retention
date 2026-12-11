"""Gemini LLM integration — factual reason classification + deterministic policy router.

Uses Gemini's response_schema constrained dynamically per TenantOfferPolicy.
Gemini classifies the subscriber's factual `churn_reason`, and Python
deterministically maps (churn_reason, telemetry, tenant.offer_policy) to the
bounded primary/alternative offer slots with strict tenant caps and truth
overrides.

Inactive threshold: 14 days (B2B ghosting signal).
Pause cap: 3 months (or lower per tenant.offer_policy).
Confidence threshold: 0.75 (before MAX_EXCHANGES force-classify).
"""

from __future__ import annotations

import asyncio
from copy import deepcopy
import json
from typing import TYPE_CHECKING, Any

from google import genai
from google.genai import types as genai_types
import structlog

from app.config import settings
from app.schemas.intent import ChurnIntent, ChurnReason
from app.schemas.policy import DEFAULT_ALLOWED_INTENTS, TenantOfferPolicy
from app.schemas.session import (
    AlternativeOffer,
    IntentClassification,
    SuggestedAction,
)
from app.services.telemetry import INACTIVE_THRESHOLD_DAYS, PAUSE_MAX_MONTHS

if TYPE_CHECKING:
    from app.models.tenant import Tenant

logger = structlog.get_logger(__name__)

# Configure Gemini client once at module load
_client = genai.Client(api_key=settings.GEMINI_API_KEY)

MODEL_NAME = "gemini-3.5-flash-lite"
FALLBACK_MODEL_NAME = "gemini-3.5-flash"
GEMINI_TIMEOUT_SECONDS = 8
CONFIDENCE_THRESHOLD = 0.75

_ACTION_TYPE_BY_INTENT: dict[ChurnIntent, str] = {
    ChurnIntent.OFFER_PAUSE: "pause",
    ChurnIntent.OFFER_DISCOUNT: "discount",
    ChurnIntent.OFFER_DOWNSELL: "downsell",
    ChurnIntent.OFFER_TRIAL_EXTENSION: "trial_extension",
    ChurnIntent.PROCESS_CANCEL: "cancel",
}

_AMBIGUOUS_FOLLOWUP_MESSAGE = (
    "I'd like to make sure we point you to the right option—could you share a "
    "bit more about what's prompting you to cancel today?"
)


def _build_suggested_action_properties(policy: TenantOfferPolicy) -> dict[str, Any]:
    """Build suggested_action JSON schema properties bounded to TenantOfferPolicy."""
    pause_max = max(1, min(PAUSE_MAX_MONTHS, policy.pause.max_months or PAUSE_MAX_MONTHS))
    discount_pct_max = max(5, policy.discount.max_percent or 30)
    discount_mo_max = max(1, policy.discount.max_months or 3)
    trial_min = policy.trial_extension.min_days
    trial_max = max(trial_min, policy.trial_extension.max_days or trial_min)

    return {
        "pause_duration_months": {
            "type": "integer",
            "nullable": True,
            "minimum": 1,
            "maximum": pause_max,
        },
        "discount_percent": {
            "type": "integer",
            "nullable": True,
            "minimum": 5,
            "maximum": discount_pct_max,
        },
        "discount_duration_months": {
            "type": "integer",
            "nullable": True,
            "minimum": 1,
            "maximum": discount_mo_max,
        },
        "target_plan_name": {
            "type": "string",
            "nullable": True,
        },
        "target_plan_price_usd": {
            "type": "number",
            "nullable": True,
        },
        "trial_extension_days": {
            "type": "integer",
            "nullable": True,
            "minimum": trial_min,
            "maximum": trial_max,
        },
        "onboarding_url": {
            "type": "string",
            "nullable": True,
        },
    }


def _build_gemini_response_schema(
    policy: TenantOfferPolicy,
    has_lite_price: bool,
) -> dict[str, Any]:
    """Build Gemini response_schema constrained dynamically to tenant policy."""
    effective = policy.effective_allowed_intents(has_lite_price=has_lite_price)
    ordered_retention = [i for i in DEFAULT_ALLOWED_INTENTS if i in effective]

    primary_intents = [i.value for i in ordered_retention] + [ChurnIntent.PROCESS_CANCEL.value]
    primary_types = [_ACTION_TYPE_BY_INTENT[i] for i in ordered_retention] + ["cancel"]
    action_props = _build_suggested_action_properties(policy)

    classification_props: dict[str, Any] = {
        "intent": {
            "type": "string",
            "enum": primary_intents,
        },
        "confidence": {
            "type": "number",
            "minimum": 0.0,
            "maximum": 1.0,
        },
        "churn_reason_summary": {
            "type": "string",
            "description": "1-2 sentence summary of why the user wants to cancel.",
        },
        "suggested_action": {
            "type": "object",
            "properties": {
                "type": {
                    "type": "string",
                    "enum": primary_types,
                },
                **deepcopy(action_props),
            },
            "required": ["type"],
        },
    }

    if policy.allow_alternative_offer and len(ordered_retention) >= 2:
        alt_intents = [i.value for i in ordered_retention]
        alt_types = [_ACTION_TYPE_BY_INTENT[i] for i in ordered_retention]
        classification_props["alternative_offer"] = {
            "type": "object",
            "nullable": True,
            "description": (
                "At most 1 optional secondary retention offer; must be null for "
                "PROCESS_CANCEL, OFFER_TRIAL_EXTENSION, or single-fit cases."
            ),
            "properties": {
                "intent": {
                    "type": "string",
                    "enum": alt_intents,
                },
                "suggested_action": {
                    "type": "object",
                    "properties": {
                        "type": {
                            "type": "string",
                            "enum": alt_types,
                        },
                        **deepcopy(action_props),
                    },
                    "required": ["type"],
                },
            },
            "required": ["intent", "suggested_action"],
        }

    return {
        "type": "object",
        "properties": {
            "ai_message": {
                "type": "string",
                "description": "The natural-language response to show the user in chat.",
            },
            "ready_to_classify": {
                "type": "boolean",
                "description": "True when the AI has enough information to classify intent.",
            },
            "churn_reason": {
                "type": "string",
                "nullable": True,
                "enum": [r.value for r in ChurnReason],
                "description": (
                    "Factual subscriber cancellation reason classified "
                    "independently of offer policy."
                ),
            },
            "classification": {
                "type": "object",
                "nullable": True,
                "description": "Only present when ready_to_classify is true.",
                "properties": classification_props,
                "required": [
                    "intent",
                    "confidence",
                    "churn_reason_summary",
                    "suggested_action",
                ],
            },
        },
        "required": ["ai_message", "ready_to_classify"],
    }


# Default V1 module-level schema kept for reference/static inspection
_SUGGESTED_ACTION_BASE_PROPERTIES: dict[str, Any] = _build_suggested_action_properties(
    TenantOfferPolicy()
)
GEMINI_RESPONSE_SCHEMA = _build_gemini_response_schema(
    TenantOfferPolicy(), has_lite_price=True
)


def _resolve_tenant_prompt_fields(
    telemetry: dict,
    tenant: Tenant | None,
    policy: TenantOfferPolicy | None = None,
) -> tuple[str, str, int]:
    """Derive (lite_tier_summary, onboarding_url, max_trial_extension_days)."""
    active_policy = policy or TenantOfferPolicy.from_tenant(tenant)
    if tenant is not None:
        if tenant.lite_price_id:
            plan_name = tenant.lite_plan_name or "Lite Plan"
            if tenant.lite_plan_price_usd is not None:
                lite_summary = f"{plan_name} (${float(tenant.lite_plan_price_usd):.2f}/mo)"
            else:
                lite_summary = plan_name
        else:
            lite_summary = "Not configured"
        onboarding_url = tenant.onboarding_url or "Not configured"
        max_trial_days = active_policy.trial_extension.max_days
        return lite_summary, onboarding_url, max_trial_days

    return (
        str(telemetry.get("lite_tier_summary") or "Not configured"),
        str(telemetry.get("onboarding_url") or "Not configured"),
        int(telemetry.get("max_trial_extension_days") or active_policy.trial_extension.max_days),
    )


def _build_system_prompt(
    telemetry: dict,
    tenant: Tenant | None = None,
    policy: TenantOfferPolicy | None = None,
) -> str:
    """Build the Gemini system prompt scoped strictly to subscriber telemetry and TenantOfferPolicy."""
    active_policy = policy or TenantOfferPolicy.from_tenant(tenant)
    has_lite_price = bool(
        (tenant is not None and tenant.lite_price_id)
        or (tenant is None and telemetry.get("lite_tier_summary") not in (None, "", "Not configured"))
    )
    effective = active_policy.effective_allowed_intents(has_lite_price=has_lite_price)
    ordered_enabled = [i for i in DEFAULT_ALLOWED_INTENTS if i in effective]
    disabled = [i for i in DEFAULT_ALLOWED_INTENTS if i not in effective]

    custom_ctx_str = (
        json.dumps(telemetry["custom_context"], indent=2)
        if telemetry.get("custom_context")
        else "None"
    )
    subscription_status = telemetry.get("subscription_status") or "active"
    lite_tier_summary, onboarding_url, max_trial_days = _resolve_tenant_prompt_fields(
        telemetry, tenant, active_policy
    )

    days_inactive = telemetry["days_inactive"]
    if subscription_status == "trialing" and ChurnIntent.OFFER_TRIAL_EXTENSION in effective:
        opening_guidance = (
            "The subscriber is currently on a trial (`subscription_status=trialing`). "
            "Ask empathetically whether they ran into any setup or onboarding blockers, "
            "or needed more time to evaluate the product."
        )
    elif days_inactive > INACTIVE_THRESHOLD_DAYS:
        opening_guidance = (
            f"The subscriber has not logged in for {days_inactive} days (> {INACTIVE_THRESHOLD_DAYS}-day "
            f"inactivity threshold). Ask empathetically about what got in the way of "
            f"their usage or if they are wrapping up a project."
        )
    elif days_inactive <= 7:
        opening_guidance = (
            f"The subscriber was active just {days_inactive} day(s) ago. "
            f"Ask what specific blocker, competitor, or capacity mismatch is prompting cancellation."
        )
    else:
        opening_guidance = (
            f"The subscriber has been inactive for {days_inactive} days (between 7 and "
            f"{INACTIVE_THRESHOLD_DAYS} days). Ask generally what changed recently or what "
            f"got in the way of their usage."
        )

    if days_inactive > INACTIVE_THRESHOLD_DAYS or ChurnIntent.OFFER_DISCOUNT not in effective:
        discount_rule = (
            f"HARD RULE: OFFER_DISCOUNT is NOT permitted for this session "
            f"(days_inactive={days_inactive}, threshold={INACTIVE_THRESHOLD_DAYS}). "
            f"You MUST NOT classify as OFFER_DISCOUNT in either primary or alternative_offer."
        )
    else:
        discount_rule = (
            f"days_inactive ({days_inactive}) <= {INACTIVE_THRESHOLD_DAYS}. "
            f"OFFER_DISCOUNT is permitted only for pure price objections when higher-priority "
            f"downsell/trial/pause conditions do not apply."
        )

    enabled_str = ", ".join(i.value for i in ordered_enabled) if ordered_enabled else "None (cancel only)"
    disabled_str = ", ".join(i.value for i in disabled) if disabled else "None"

    hierarchy_lines: list[str] = []
    if ChurnIntent.OFFER_PAUSE in effective:
        downsell_alt = (
            "; optional alternative_offer: OFFER_DOWNSELL (if Lite Tier Available "
            'is NOT "Not configured") for subscribers who want occasional low-volume access'
            if active_policy.allow_alternative_offer and ChurnIntent.OFFER_DOWNSELL in effective
            else ""
        )
        hierarchy_lines.append(
            "1. Zero current need (finished project, no need right now, temporary break, off-season)\n"
            f"   -> Primary OFFER_PAUSE ($0/mo){downsell_alt}."
        )
    else:
        hierarchy_lines.append(
            "1. Zero current need -> OFFER_PAUSE is disabled for this tenant; fall back to an enabled offer or PROCESS_CANCEL."
        )

    if ChurnIntent.OFFER_DOWNSELL in effective:
        pause_alt = (
            "; optional alternative_offer: OFFER_PAUSE if also inactive >14d or stepping away temporarily"
            if active_policy.allow_alternative_offer and ChurnIntent.OFFER_PAUSE in effective
            else ""
        )
        hierarchy_lines.append(
            "2. Ongoing low-volume need (wasted tokens, unused seats, unused Pro tier)\n"
            "   -> Primary OFFER_DOWNSELL (overrides passive inactivity telemetry whenever Lite Tier Available\n"
            f'   is NOT "Not configured"){pause_alt}.'
        )
    else:
        hierarchy_lines.append(
            "2. Ongoing low-volume need -> OFFER_DOWNSELL is disabled for this tenant; use an enabled fallback or PROCESS_CANCEL."
        )

    if ChurnIntent.OFFER_TRIAL_EXTENSION in effective:
        hierarchy_lines.append(
            f"3. Trialing status or setup/onboarding friction -> Primary OFFER_TRIAL_EXTENSION\n"
            f"   ({active_policy.trial_extension.min_days} to {max_trial_days} days + onboarding_url) only (alternative_offer = null)."
        )
    else:
        hierarchy_lines.append(
            "3. Setup/onboarding friction -> OFFER_TRIAL_EXTENSION is disabled for this tenant; use an enabled fallback or PROCESS_CANCEL."
        )

    if ChurnIntent.OFFER_DISCOUNT in effective and days_inactive <= INACTIVE_THRESHOLD_DAYS:
        downsell_price_alt = (
            "; optional alternative_offer: OFFER_DOWNSELL."
            if active_policy.allow_alternative_offer and ChurnIntent.OFFER_DOWNSELL in effective
            else "."
        )
        hierarchy_lines.append(
            f"4. Pure price objection (active user) -> Primary OFFER_DISCOUNT{downsell_price_alt}"
        )
    else:
        hierarchy_lines.append(
            "4. Pure price objection -> OFFER_DISCOUNT is disabled or prohibited for this session; use an enabled fallback or PROCESS_CANCEL."
        )

    hierarchy_lines.append(
        "5. Explicit refusal / shutdown -> PROCESS_CANCEL only (alternative_offer = null)."
    )
    hierarchy_block = "\n".join(hierarchy_lines)

    alt_rule = (
        "2. Bounded choice rule: Include `alternative_offer` ONLY when two distinct enabled retention options\n"
        "   genuinely fit (e.g., Pause + Lite, or active Discount + Lite). Leave `alternative_offer = null`\n"
        "   for OFFER_TRIAL_EXTENSION, single-fit cases, and PROCESS_CANCEL."
        if active_policy.allow_alternative_offer and len(ordered_enabled) >= 2
        else "2. Single-offer rule: Return ONLY a primary offer (do NOT include `alternative_offer`)."
    )

    return f"""You are a churn-prevention specialist for a B2B SaaS product. First classify
the subscriber's factual `churn_reason` (`TEMPORARY_BREAK`, `LOW_USAGE`,
`PRICE_OBJECTION`, `SETUP_BLOCKER`, `HARD_CANCEL`, or `AMBIGUOUS`), and ONLY
propose offers strictly permitted by this business's Offer Policy.

## Subscriber Context
- Stripe Customer ID: {telemetry['stripe_customer_id']}
- Subscription Tier: {telemetry['subscription_tier']}
- Subscription Status: {subscription_status}
- Monthly Spend: ${telemetry['monthly_spend_usd']:.2f}
- Last Active Date: {telemetry['last_active_date']}
- Days Since Last Active: {days_inactive}
- Lite Tier Available: {lite_tier_summary}
- Onboarding URL: {onboarding_url}
- Max Trial Extension Days: {max_trial_days}
- Custom Context: {custom_ctx_str}

## Tenant Offer Policy (STRICT ENFORCEMENT)
- Allowed Retention Offers: {enabled_str}
- Disabled Offers (NEVER propose or mention): {disabled_str}
- Allow Alternative Offer: {active_policy.allow_alternative_offer}
- Pause Cap: max {active_policy.pause.max_months} month(s)
- Discount Caps: max {active_policy.discount.max_percent}% off, max {active_policy.discount.max_months} month(s) duration
- Trial Extension Bounds: {active_policy.trial_extension.min_days} to {max_trial_days} days

## Conversation Guidance
{opening_guidance}

## Offer-Routing Priority Hierarchy & Bounded Choice (STRICT ORDER)
Return 1 Primary Offer and at most 1 optional `alternative_offer` (never 3+ offers):
{hierarchy_block}

## Classification Rules
1. Be empathetic, concise, and human. Banned jargon: NEVER say "downsell", "churn",
   "retention offer", or "telemetry" to the subscriber in ai_message.
{alt_rule}
3. Copy alignment rule: `ai_message` MUST only mention offers that are actually present in
   `classification` (never mention or hint at disabled offers).
4. Turn 1 is generated deterministically before you are called. Use the subscriber's reply plus telemetry to ask at most 1-2 targeted follow-up questions if needed before classifying.
5. {discount_rule}
6. Do NOT classify OFFER_DOWNSELL (in primary or `alternative_offer`) if Lite Tier Available is "Not configured" or disabled.
7. When you have enough information, classify `churn_reason` + `classification` and present only the enabled offer(s) naturally in ai_message.
8. Discount caps: max {active_policy.discount.max_percent}% off, max {active_policy.discount.max_months} months duration.
9. Pause caps: max {active_policy.pause.max_months} months.
10. Trial extension bounds: {active_policy.trial_extension.min_days} to {max_trial_days} days.
11. If `churn_reason` is `AMBIGUOUS` or confidence < {CONFIDENCE_THRESHOLD}, set ready_to_classify=false, omit classification, and ask a clarifying follow-up question.
"""


def _build_gemini_messages(
    conversation_history: list[dict[str, str]],
) -> list[dict]:
    """Build a strictly alternating user/model Gemini message list."""
    messages: list[dict] = [
        {
            "role": "user",
            "parts": [
                {
                    "text": (
                        "The subscriber just clicked Cancel Subscription. "
                        "Respond with your contextual opening question based on their telemetry."
                    )
                }
            ],
        }
    ]

    for msg in conversation_history:
        role = "user" if msg["role"] == "user" else "model"
        messages.append({"role": role, "parts": [{"text": msg["content"]}]})

    return messages


def _empty_action_dict() -> dict[str, Any]:
    return {
        "type": "cancel",
        "pause_duration_months": None,
        "discount_percent": None,
        "discount_duration_months": None,
        "target_plan_name": None,
        "target_plan_price_usd": None,
        "trial_extension_days": None,
        "onboarding_url": None,
    }


def _build_action_for_intent(
    intent: ChurnIntent,
    raw_action: dict[str, Any] | None,
    tenant: Tenant | None,
    policy: TenantOfferPolicy,
    *,
    default_pause_months: int | None = None,
    default_discount_percent: int | None = None,
    default_discount_months: int | None = None,
) -> tuple[dict[str, Any], bool]:
    """Construct a policy-clamped SuggestedAction dict for a resolved intent.

    Returns (action_dict, was_clamped).
    """
    src = dict(raw_action or {})
    matching_type = src.get("type") == _ACTION_TYPE_BY_INTENT[intent]
    action = _empty_action_dict()
    action["type"] = _ACTION_TYPE_BY_INTENT[intent]
    clamped = not matching_type

    if intent == ChurnIntent.OFFER_PAUSE:
        max_months = max(1, min(PAUSE_MAX_MONTHS, policy.pause.max_months or 1))
        fallback_months = default_pause_months if default_pause_months is not None else max_months
        fallback_months = min(max(fallback_months, 1), max_months)
        raw_months = src.get("pause_duration_months") if matching_type else None
        if raw_months is not None:
            requested = int(raw_months)
            bounded = min(max(requested, 1), max_months)
            if bounded != requested:
                clamped = True
        else:
            bounded = fallback_months
        action["pause_duration_months"] = bounded
        return action, clamped

    if intent == ChurnIntent.OFFER_DISCOUNT:
        max_pct = max(5, policy.discount.max_percent)
        max_mo = max(1, policy.discount.max_months)
        fallback_pct = min(default_discount_percent or 20, max_pct)
        fallback_mo = min(default_discount_months or 2, max_mo)

        raw_pct = src.get("discount_percent") if matching_type else None
        raw_mo = src.get("discount_duration_months") if matching_type else None

        if raw_pct is not None:
            req_pct = int(raw_pct)
            pct = min(max(req_pct, 5), max_pct)
            if pct != req_pct:
                clamped = True
        else:
            pct = max(5, fallback_pct)

        if raw_mo is not None:
            req_mo = int(raw_mo)
            mo = min(max(req_mo, 1), max_mo)
            if mo != req_mo:
                clamped = True
        else:
            mo = max(1, fallback_mo)

        action["discount_percent"] = pct
        action["discount_duration_months"] = mo
        return action, clamped

    if intent == ChurnIntent.OFFER_DOWNSELL:
        if tenant is not None:
            plan_name = tenant.lite_plan_name or "Lite Plan"
            plan_price = (
                float(tenant.lite_plan_price_usd)
                if tenant.lite_plan_price_usd is not None
                else None
            )
            orig_name = src.get("target_plan_name") if matching_type else None
            orig_price = src.get("target_plan_price_usd") if matching_type else None
            clamped = (
                not matching_type
                or (orig_name is not None and orig_name != plan_name)
                or (
                    orig_price is not None
                    and plan_price is not None
                    and float(orig_price) != plan_price
                )
            )
        else:
            plan_name = src.get("target_plan_name") or "Lite Plan"
            plan_price = src.get("target_plan_price_usd")
            clamped = not matching_type
        action["target_plan_name"] = plan_name
        action["target_plan_price_usd"] = plan_price
        return action, clamped

    if intent == ChurnIntent.OFFER_TRIAL_EXTENSION:
        min_days = policy.trial_extension.min_days
        max_days = max(min_days, policy.trial_extension.max_days)
        raw_days = src.get("trial_extension_days") if matching_type else None
        if raw_days is not None:
            req_days = int(raw_days)
            days = min(max(req_days, min_days), max_days)
            if days != req_days:
                clamped = True
        else:
            days = min(max(14, min_days), max_days)
        action["trial_extension_days"] = days
        action["onboarding_url"] = (
            tenant.onboarding_url
            if tenant is not None
            else src.get("onboarding_url")
        )
        return action, clamped

    return action, False


def _describe_offer_for_subscriber(intent: ChurnIntent, action: dict[str, Any]) -> str:
    """Format an offer cleanly without internal SaaS jargon."""
    if intent == ChurnIntent.OFFER_PAUSE:
        months = int(action.get("pause_duration_months") or 1)
        unit = "month" if months == 1 else "months"
        return f"pausing your subscription at $0/month for {months} {unit}"
    if intent == ChurnIntent.OFFER_DISCOUNT:
        pct = int(action.get("discount_percent") or 20)
        months = int(action.get("discount_duration_months") or 2)
        unit = "month" if months == 1 else "months"
        return f"{pct}% off for the next {months} {unit}"
    if intent == ChurnIntent.OFFER_DOWNSELL:
        name = action.get("target_plan_name") or "Lite Plan"
        price = action.get("target_plan_price_usd")
        if price is not None:
            return f"switching to {name} (${float(price):g}/mo)"
        return f"switching to {name}"
    if intent == ChurnIntent.OFFER_TRIAL_EXTENSION:
        days = int(action.get("trial_extension_days") or 14)
        return f"extending your evaluation by {days} days at $0"
    return "cancelling your subscription"


def _rewrite_safe_ai_message(
    primary_intent: ChurnIntent,
    primary_action: dict[str, Any],
    alternative_intent: ChurnIntent | None = None,
    alternative_action: dict[str, Any] | None = None,
) -> str:
    """Generate safe, jargon-free subscriber copy matching only final routed offer(s)."""
    if primary_intent == ChurnIntent.PROCESS_CANCEL:
        return (
            "I completely understand, and I'm sorry to see you go. "
            "You can confirm cancellation directly below whenever you're ready."
        )

    primary_desc = _describe_offer_for_subscriber(primary_intent, primary_action)
    if alternative_intent is not None and alternative_action is not None:
        alt_desc = _describe_offer_for_subscriber(alternative_intent, alternative_action)
        return (
            f"I completely understand. To give you a better fit right now, I can offer "
            f"{primary_desc}, or alternatively {alt_desc}. Choose whichever works best below."
        )

    return (
        f"I completely understand. To help right now, I can offer {primary_desc}. "
        "You can accept that option below or continue with cancellation."
    )


def _infer_churn_reason(
    raw: dict[str, Any],
    classification: dict[str, Any] | None,
) -> ChurnReason | None:
    """Resolve factual ChurnReason from LLM output, falling back for legacy mocks."""
    raw_reason = raw.get("churn_reason")
    if isinstance(raw_reason, str):
        try:
            return ChurnReason(raw_reason)
        except ValueError:
            pass

    if not classification:
        return None

    intent_val = str(classification.get("intent") or "")
    mapping = {
        ChurnIntent.OFFER_PAUSE.value: ChurnReason.TEMPORARY_BREAK,
        ChurnIntent.OFFER_DOWNSELL.value: ChurnReason.LOW_USAGE,
        ChurnIntent.OFFER_DISCOUNT.value: ChurnReason.PRICE_OBJECTION,
        ChurnIntent.OFFER_TRIAL_EXTENSION.value: ChurnReason.SETUP_BLOCKER,
        ChurnIntent.PROCESS_CANCEL.value: ChurnReason.HARD_CANCEL,
    }
    return mapping.get(intent_val)


def _first_enabled(
    candidates: list[ChurnIntent],
    effective: set[ChurnIntent],
) -> ChurnIntent:
    for candidate in candidates:
        if candidate == ChurnIntent.PROCESS_CANCEL or candidate in effective:
            return candidate
    return ChurnIntent.PROCESS_CANCEL


def _resolve_raw_slot(
    slot_intent: ChurnIntent,
    raw_primary_intent: ChurnIntent | None,
    raw_primary_action: dict[str, Any],
    raw_alt_intent: ChurnIntent | None,
    raw_alt_action: dict[str, Any],
) -> dict[str, Any]:
    if raw_alt_intent == slot_intent:
        return raw_alt_action
    if raw_primary_intent == slot_intent:
        return raw_primary_action
    return {}


def route_policy_offers(
    raw: dict[str, Any],
    days_inactive: int,
    tenant: Tenant | None = None,
    *,
    policy: TenantOfferPolicy | None = None,
    force_classify: bool = False,
    exchange_count: int = 0,
) -> dict[str, Any]:
    """Deterministically route (churn_reason, telemetry, TenantOfferPolicy) to offers.

    Enforces:
    - Confidence >= 0.75 / AMBIGUOUS deferral before force_classify
    - Per-tenant allowed_intents & allow_alternative_offer filtering
    - days_inactive > 14 prohibition on OFFER_DISCOUNT in both slots
    - Tenant numeric caps and DB truth overrides on both slots
    - Rewriting ai_message whenever an offer was overridden, stripped, or capped
    """
    active_policy = policy or TenantOfferPolicy.from_tenant(tenant)
    has_lite_price = bool(tenant is not None and tenant.lite_price_id)
    effective = active_policy.effective_allowed_intents(has_lite_price=has_lite_price)

    classification = raw.get("classification")
    ready = bool(raw.get("ready_to_classify", False))
    churn_reason = _infer_churn_reason(raw, classification if isinstance(classification, dict) else None)

    if not ready or not isinstance(classification, dict):
        if churn_reason is not None:
            raw["churn_reason"] = churn_reason.value
        return raw

    confidence = float(classification.get("confidence", 0.0))

    # Ambiguity gate (confidence < 0.75 or AMBIGUOUS) defers classification pre-cap
    if not force_classify and (
        churn_reason is None
        or churn_reason == ChurnReason.AMBIGUOUS
        or confidence < CONFIDENCE_THRESHOLD
    ):
        logger.info(
            "classification_deferred_ambiguity_gate",
            churn_reason=churn_reason.value if churn_reason else None,
            confidence=confidence,
            exchange_count=exchange_count,
        )
        raw["ready_to_classify"] = False
        raw["classification"] = None
        if churn_reason is not None:
            raw["churn_reason"] = churn_reason.value
        # Never show an offer pitch when classification was deferred
        raw["ai_message"] = _AMBIGUOUS_FOLLOWUP_MESSAGE
        return raw

    if churn_reason is None or churn_reason == ChurnReason.AMBIGUOUS:
        churn_reason = (
            ChurnReason.TEMPORARY_BREAK
            if days_inactive > INACTIVE_THRESHOLD_DAYS
            else ChurnReason.HARD_CANCEL
        )

    raw["churn_reason"] = churn_reason.value

    try:
        orig_primary_intent = ChurnIntent(str(classification.get("intent") or ""))
    except ValueError:
        orig_primary_intent = ChurnIntent.PROCESS_CANCEL

    orig_primary_action = dict(classification.get("suggested_action") or {})
    alt_raw = classification.get("alternative_offer")
    orig_alt_intent: ChurnIntent | None = None
    orig_alt_action: dict[str, Any] = {}
    if isinstance(alt_raw, dict) and alt_raw.get("intent") is not None:
        try:
            orig_alt_intent = ChurnIntent(str(alt_raw["intent"]))
            orig_alt_action = dict(alt_raw.get("suggested_action") or {})
        except ValueError:
            orig_alt_intent = None

    discount_allowed = (
        ChurnIntent.OFFER_DISCOUNT in effective
        and days_inactive <= INACTIVE_THRESHOLD_DAYS
    )
    effective_for_user = set(effective)
    if not discount_allowed:
        effective_for_user.discard(ChurnIntent.OFFER_DISCOUNT)

    # Deterministic (churn_reason, telemetry, policy) routing matrix
    default_pause_months: int | None = None
    if churn_reason == ChurnReason.TEMPORARY_BREAK:
        final_primary = _first_enabled(
            [ChurnIntent.OFFER_PAUSE, ChurnIntent.OFFER_DOWNSELL, ChurnIntent.PROCESS_CANCEL],
            effective_for_user,
        )
    elif churn_reason == ChurnReason.LOW_USAGE:
        fallback_order = (
            [ChurnIntent.OFFER_DOWNSELL, ChurnIntent.OFFER_PAUSE, ChurnIntent.PROCESS_CANCEL]
            if days_inactive > INACTIVE_THRESHOLD_DAYS
            else [
                ChurnIntent.OFFER_DOWNSELL,
                ChurnIntent.OFFER_DISCOUNT,
                ChurnIntent.PROCESS_CANCEL,
            ]
        )
        final_primary = _first_enabled(fallback_order, effective_for_user)
        if not has_lite_price and final_primary == ChurnIntent.OFFER_PAUSE:
            default_pause_months = min(2, max(1, active_policy.pause.max_months))
    elif churn_reason == ChurnReason.PRICE_OBJECTION:
        if days_inactive > INACTIVE_THRESHOLD_DAYS:
            final_primary = _first_enabled(
                [ChurnIntent.OFFER_PAUSE, ChurnIntent.OFFER_DOWNSELL, ChurnIntent.PROCESS_CANCEL],
                effective_for_user,
            )
        else:
            final_primary = _first_enabled(
                [ChurnIntent.OFFER_DISCOUNT, ChurnIntent.OFFER_DOWNSELL, ChurnIntent.PROCESS_CANCEL],
                effective_for_user,
            )
    elif churn_reason == ChurnReason.SETUP_BLOCKER:
        final_primary = _first_enabled(
            [
                ChurnIntent.OFFER_TRIAL_EXTENSION,
                ChurnIntent.OFFER_PAUSE,
                ChurnIntent.PROCESS_CANCEL,
            ],
            effective_for_user,
        )
    else:  # HARD_CANCEL
        final_primary = ChurnIntent.PROCESS_CANCEL

    prim_source_action = _resolve_raw_slot(
        final_primary,
        orig_primary_intent,
        orig_primary_action,
        orig_alt_intent,
        orig_alt_action,
    )
    final_primary_action, primary_clamped = _build_action_for_intent(
        final_primary,
        prim_source_action,
        tenant,
        active_policy,
        default_pause_months=default_pause_months,
    )

    # Bounded optional alternative_offer resolution
    final_alt_intent: ChurnIntent | None = None
    final_alt_action: dict[str, Any] | None = None
    alt_clamped = False

    allowed_alt_candidates: dict[ChurnReason, set[ChurnIntent]] = {
        ChurnReason.TEMPORARY_BREAK: {ChurnIntent.OFFER_DOWNSELL},
        ChurnReason.LOW_USAGE: {ChurnIntent.OFFER_PAUSE},
        ChurnReason.PRICE_OBJECTION: {ChurnIntent.OFFER_DOWNSELL},
        ChurnReason.SETUP_BLOCKER: set(),
        ChurnReason.HARD_CANCEL: set(),
    }

    if (
        orig_alt_intent is not None
        and active_policy.allow_alternative_offer
        and final_primary not in (ChurnIntent.PROCESS_CANCEL, ChurnIntent.OFFER_TRIAL_EXTENSION)
    ):
        permitted_alts = (
            allowed_alt_candidates.get(churn_reason, set()) & effective_for_user
        ) - {final_primary}
        if orig_alt_intent in permitted_alts:
            final_alt_intent = orig_alt_intent
            final_alt_action, alt_clamped = _build_action_for_intent(
                final_alt_intent,
                orig_alt_action,
                tenant,
                active_policy,
            )

    classification["intent"] = final_primary.value
    classification["suggested_action"] = final_primary_action
    classification["alternative_offer"] = (
        {
            "intent": final_alt_intent.value,
            "suggested_action": final_alt_action,
        }
        if final_alt_intent is not None and final_alt_action is not None
        else None
    )

    primary_changed = final_primary != orig_primary_intent
    alt_stripped_or_changed = (
        orig_alt_intent is not None and final_alt_intent != orig_alt_intent
    )

    if primary_changed or alt_stripped_or_changed or primary_clamped or alt_clamped:
        if primary_changed:
            logger.warning(
                "policy_primary_offer_routed",
                churn_reason=churn_reason.value,
                original_intent=orig_primary_intent.value,
                routed_intent=final_primary.value,
                days_inactive=days_inactive,
            )
        if alt_stripped_or_changed:
            logger.info(
                "alternative_offer_dropped",
                primary_intent=final_primary.value,
                original_alternative_intent=orig_alt_intent.value if orig_alt_intent else None,
                days_inactive=days_inactive,
            )

        if primary_clamped or alt_clamped or primary_changed or alt_stripped_or_changed:
            raw["ai_message"] = _rewrite_safe_ai_message(
                final_primary,
                final_primary_action,
                final_alt_intent,
                final_alt_action,
            )

    return raw


def _apply_server_side_overrides(
    raw: dict,
    days_inactive: int,
    tenant: Tenant | None = None,
) -> dict:
    """Apply deterministic post-LLM safety, policy routing, and Tenant DB overrides."""
    return route_policy_offers(
        raw,
        days_inactive=days_inactive,
        tenant=tenant,
        policy=TenantOfferPolicy.from_tenant(tenant),
        force_classify=True,
    )


def _parse_suggested_action(action_data: dict) -> SuggestedAction:
    """Validate and construct a SuggestedAction Pydantic model from dict data."""
    return SuggestedAction(
        type=action_data["type"],
        pause_duration_months=action_data.get("pause_duration_months"),
        discount_percent=action_data.get("discount_percent"),
        discount_duration_months=action_data.get("discount_duration_months"),
        target_plan_name=action_data.get("target_plan_name"),
        target_plan_price_usd=action_data.get("target_plan_price_usd"),
        trial_extension_days=action_data.get("trial_extension_days"),
        onboarding_url=action_data.get("onboarding_url"),
    )


def _parse_classification(raw_classification: dict) -> IntentClassification:
    """Parse and validate Gemini's classification dict into our Pydantic schema."""
    suggested_action = _parse_suggested_action(raw_classification.get("suggested_action", {}))
    alt_raw = raw_classification.get("alternative_offer")
    alternative_offer: AlternativeOffer | None = None
    if isinstance(alt_raw, dict):
        alternative_offer = AlternativeOffer(
            intent=ChurnIntent(alt_raw["intent"]),
            suggested_action=_parse_suggested_action(alt_raw.get("suggested_action", {})),
        )

    return IntentClassification(
        intent=ChurnIntent(raw_classification["intent"]),
        confidence=float(raw_classification["confidence"]),
        churn_reason_summary=raw_classification["churn_reason_summary"][:500],
        suggested_action=suggested_action,
        alternative_offer=alternative_offer,
    )


async def call_gemini(
    telemetry: dict,
    conversation_history: list[dict[str, str]],
    force_classify: bool = False,
    tenant: Tenant | None = None,
    exchange_count: int = 0,
    max_exchanges: int = 5,
) -> tuple[str, bool, IntentClassification | None, dict]:
    """Call Gemini with conversation history and return policy-routed structured output."""
    policy = TenantOfferPolicy.from_tenant(tenant)
    has_lite_price = bool(tenant is not None and tenant.lite_price_id)
    system_prompt = _build_system_prompt(telemetry, tenant=tenant, policy=policy)
    response_schema = _build_gemini_response_schema(policy, has_lite_price=has_lite_price)

    if force_classify:
        system_prompt += (
            f"\n\n[SYSTEM OVERRIDE: Maximum exchanges ({max_exchanges}) reached. You MUST classify now. "
            "Set ready_to_classify=true and provide your best churn_reason and classification based on "
            "the conversation so far.]"
        )

    messages = _build_gemini_messages(conversation_history)

    config = genai_types.GenerateContentConfig(
        system_instruction=system_prompt,
        response_mime_type="application/json",
        response_schema=response_schema,
        temperature=0.3,
        max_output_tokens=1024,
    )

    last_exc: Exception | None = None
    raw: dict[str, Any] | None = None
    for candidate_model in (MODEL_NAME, FALLBACK_MODEL_NAME):
        try:
            response = await asyncio.to_thread(
                _client.models.generate_content,
                model=candidate_model,
                contents=messages,
                config=config,
            )
            raw_text = (response.text or "").strip()
            try:
                raw = json.loads(raw_text)
            except json.JSONDecodeError:
                start, end = raw_text.find("{"), raw_text.rfind("}")
                if start != -1 and end > start:
                    raw = json.loads(raw_text[start : end + 1])
                else:
                    raise
            break
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "gemini_model_attempt_failed",
                model=candidate_model,
                error=str(exc),
            )

    if raw is None:
        logger.error("gemini_api_error", error=str(last_exc))
        raise GeminiFallbackError(f"Gemini call failed: {last_exc}") from last_exc

    raw = route_policy_offers(
        raw,
        days_inactive=telemetry["days_inactive"],
        tenant=tenant,
        policy=policy,
        force_classify=force_classify,
        exchange_count=exchange_count,
    )

    ai_message: str = raw.get("ai_message", "")
    ready: bool = bool(raw.get("ready_to_classify", False))

    classification: IntentClassification | None = None
    if ready and raw.get("classification"):
        try:
            classification = _parse_classification(raw["classification"])
            raw["classification"] = classification.model_dump(mode="json")
        except Exception as exc:
            logger.error("classification_parse_error", error=str(exc), raw=raw)
            ready = False

    logger.info(
        "gemini_response",
        ready_to_classify=ready,
        churn_reason=raw.get("churn_reason"),
        intent=classification.intent if classification else None,
        confidence=classification.confidence if classification else None,
        days_inactive=telemetry["days_inactive"],
    )

    return ai_message, ready, classification, raw


class GeminiFallbackError(Exception):
    """Raised when Gemini is unavailable or returns unparseable output."""
