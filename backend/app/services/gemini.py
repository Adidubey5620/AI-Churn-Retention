"""Gemini LLM integration — intent classification and conversational responses.

Uses Gemini's response_schema for guaranteed structured output.
All classification results are validated through Pydantic schemas and
enforced against PostgreSQL Tenant ground truth.

Inactive threshold: 14 days (B2B ghosting signal).
Pause cap: 3 months.
"""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any

from google import genai
from google.genai import types as genai_types
import structlog

from app.config import settings
from app.schemas.intent import ChurnIntent
from app.schemas.session import IntentClassification, SuggestedAction
from app.services.telemetry import INACTIVE_THRESHOLD_DAYS, PAUSE_MAX_MONTHS

if TYPE_CHECKING:
    from app.models.tenant import Tenant

logger = structlog.get_logger(__name__)

# Configure Gemini client once at module load
_client = genai.Client(api_key=settings.GEMINI_API_KEY)

MODEL_NAME = "gemini-3.5-flash-lite"
FALLBACK_MODEL_NAME = "gemini-3.5-flash"
GEMINI_TIMEOUT_SECONDS = 8

# ---------------------------------------------------------------------------
# Structured output schema for Gemini response_schema parameter (Phase 4A)
# ---------------------------------------------------------------------------
GEMINI_RESPONSE_SCHEMA = {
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
        "classification": {
            "type": "object",
            "nullable": True,
            "description": "Only present when ready_to_classify is true.",
            "properties": {
                "intent": {
                    "type": "string",
                    "enum": [
                        "OFFER_PAUSE",
                        "OFFER_DISCOUNT",
                        "OFFER_DOWNSELL",
                        "OFFER_TRIAL_EXTENSION",
                        "PROCESS_CANCEL",
                    ],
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
                            "enum": [
                                "pause",
                                "discount",
                                "downsell",
                                "trial_extension",
                                "cancel",
                            ],
                        },
                        "pause_duration_months": {
                            "type": "integer",
                            "nullable": True,
                            "minimum": 1,
                            "maximum": PAUSE_MAX_MONTHS,
                        },
                        "discount_percent": {
                            "type": "integer",
                            "nullable": True,
                            "minimum": 5,
                            "maximum": 30,
                        },
                        "discount_duration_months": {
                            "type": "integer",
                            "nullable": True,
                            "minimum": 1,
                            "maximum": 3,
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
                            "minimum": 7,
                            "maximum": 30,
                        },
                        "onboarding_url": {
                            "type": "string",
                            "nullable": True,
                        },
                    },
                    "required": ["type"],
                },
            },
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


def _resolve_tenant_prompt_fields(
    telemetry: dict,
    tenant: Tenant | None,
) -> tuple[str, str, int]:
    """Derive (lite_tier_summary, onboarding_url, max_trial_extension_days) from Tenant or telemetry."""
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
        max_trial_days = tenant.max_trial_extension_days
        return lite_summary, onboarding_url, max_trial_days

    return (
        str(telemetry.get("lite_tier_summary") or "Not configured"),
        str(telemetry.get("onboarding_url") or "Not configured"),
        int(telemetry.get("max_trial_extension_days") or 21),
    )


def _build_system_prompt(telemetry: dict, tenant: Tenant | None = None) -> str:
    """Build the Gemini system prompt injected with subscriber telemetry and Tenant config."""
    custom_ctx_str = (
        json.dumps(telemetry["custom_context"], indent=2)
        if telemetry.get("custom_context")
        else "None"
    )
    subscription_status = telemetry.get("subscription_status") or "active"
    lite_tier_summary, onboarding_url, max_trial_days = _resolve_tenant_prompt_fields(
        telemetry, tenant
    )

    days_inactive = telemetry["days_inactive"]
    if subscription_status == "trialing":
        opening_guidance = (
            "The subscriber is currently on a trial (`subscription_status=trialing`). "
            "Ask empathetically whether they ran into any setup or onboarding blockers, "
            "or needed more time to evaluate the product."
        )
    elif days_inactive > INACTIVE_THRESHOLD_DAYS:
        opening_guidance = (
            f"The subscriber has not logged in for {days_inactive} days (> {INACTIVE_THRESHOLD_DAYS}-day "
            f"inactivity threshold). Ask empathetically about whether they found "
            f"time to set things up, or if the onboarding was too hard."
        )
    elif days_inactive <= 7:
        opening_guidance = (
            f"The subscriber was active just {days_inactive} day(s) ago. "
            f"Ask what competitor or alternative they're considering, what specific "
            f"feature is missing, or if they are not using all of their current plan capacity."
        )
    else:
        opening_guidance = (
            f"The subscriber has been inactive for {days_inactive} days (between 7 and "
            f"{INACTIVE_THRESHOLD_DAYS} days). Ask generally what changed recently or what "
            f"got in the way of their usage."
        )

    if days_inactive > INACTIVE_THRESHOLD_DAYS:
        discount_rule = (
            f"HARD RULE: days_inactive ({days_inactive}) > {INACTIVE_THRESHOLD_DAYS}. "
            f"You MUST NOT classify as OFFER_DISCOUNT. Choose OFFER_DOWNSELL (if underutilized "
            f"and Lite Tier is configured), OFFER_TRIAL_EXTENSION (if setup/onboarding friction), "
            f"OFFER_PAUSE, or PROCESS_CANCEL."
        )
    else:
        discount_rule = (
            f"days_inactive ({days_inactive}) <= {INACTIVE_THRESHOLD_DAYS}. "
            f"OFFER_DISCOUNT is permitted only for pure price objections when higher-priority "
            f"downsell/trial/pause conditions do not apply."
        )

    return f"""You are a churn-prevention specialist for a B2B SaaS product. Your job is to
understand why a subscriber wants to cancel and classify their intent into one
of five categories so the system can take the appropriate billing action.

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

## Opening Message Guidance
{opening_guidance}

## Offer-Routing Priority Hierarchy (STRICT ORDER)
1. Explicit underutilization (wasted tokens, unused seats, unused Pro tier) -> OFFER_DOWNSELL
   (overrides passive inactivity telemetry whenever Lite Tier Available is NOT "Not configured").
2. Trialing status or setup/onboarding friction -> OFFER_TRIAL_EXTENSION
   (7 to {max_trial_days} days + onboarding_url).
3. Temporary break / off-season / 21+ days inactive without quota or onboarding complaint -> OFFER_PAUSE.
4. Pure price objection (active user) -> OFFER_DISCOUNT.
5. Explicit refusal / shutdown -> PROCESS_CANCEL.

## Classification Rules
1. Be empathetic, concise, and human. No corporate jargon.
2. Ask a maximum of 2 follow-up questions before classifying.
3. {discount_rule}
4. Do NOT classify OFFER_DOWNSELL if Lite Tier Available is "Not configured".
5. When you have enough information, classify and present the offer naturally in ai_message.
6. Discount caps: max 30% off, max 3 months duration.
7. Pause caps: max {PAUSE_MAX_MONTHS} months.
8. Trial extension bounds: 7 to {max_trial_days} days.
9. If confidence < 0.6, do NOT classify — ask a follow-up question instead.
10. Set ready_to_classify=false and omit classification when asking follow-ups.
"""


def _build_gemini_messages(
    conversation_history: list[dict[str, str]],
) -> list[dict]:
    """Build a strictly alternating user/model Gemini message list.

    The system prompt is passed via GenerateContentConfig.system_instruction,
    and an initial user trigger ensures the conversation always starts with a
    user turn and ends with a user turn (required by the Gemini API).
    """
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


def _apply_server_side_overrides(
    raw: dict,
    days_inactive: int,
    tenant: Tenant | None = None,
) -> dict:
    """Apply deterministic post-LLM safety and Tenant DB truth overrides.

    1. Missing Lite plan fallback: OFFER_DOWNSELL with tenant.lite_price_id is None
       rewrites to OFFER_PAUSE (>14d inactive) or OFFER_DISCOUNT (active).
    2. Inactive guard: strictly scoped to OFFER_DISCOUNT -> OFFER_PAUSE when
       days_inactive > 14 (never overrides OFFER_DOWNSELL or OFFER_TRIAL_EXTENSION).
    3. Tenant DB truth overrides:
       - OFFER_DOWNSELL: overwrite target_plan_name and float(lite_plan_price_usd).
       - OFFER_TRIAL_EXTENSION: clamp trial_extension_days to 7..max_trial_extension_days
         and overwrite onboarding_url from Tenant.
    """
    classification = raw.get("classification")
    if not classification:
        return raw

    intent = classification.get("intent")
    action = classification.setdefault("suggested_action", {})

    # 1. Missing Lite plan fallback
    if intent == "OFFER_DOWNSELL" and (tenant is None or not tenant.lite_price_id):
        if days_inactive > INACTIVE_THRESHOLD_DAYS:
            logger.warning(
                "downsell_fallback_applied",
                fallback_intent="OFFER_PAUSE",
                days_inactive=days_inactive,
                reason="lite_price_id_missing",
            )
            classification["intent"] = "OFFER_PAUSE"
            classification["suggested_action"] = {
                "type": "pause",
                "pause_duration_months": 2,
                "discount_percent": None,
                "discount_duration_months": None,
                "target_plan_name": None,
                "target_plan_price_usd": None,
                "trial_extension_days": None,
                "onboarding_url": None,
            }
        else:
            logger.warning(
                "downsell_fallback_applied",
                fallback_intent="OFFER_DISCOUNT",
                days_inactive=days_inactive,
                reason="lite_price_id_missing",
            )
            classification["intent"] = "OFFER_DISCOUNT"
            classification["suggested_action"] = {
                "type": "discount",
                "pause_duration_months": None,
                "discount_percent": 20,
                "discount_duration_months": 2,
                "target_plan_name": None,
                "target_plan_price_usd": None,
                "trial_extension_days": None,
                "onboarding_url": None,
            }
        intent = classification["intent"]
        action = classification["suggested_action"]

    # 2. Inactive guard — strictly scoped to OFFER_DISCOUNT -> OFFER_PAUSE
    if days_inactive > INACTIVE_THRESHOLD_DAYS and intent == "OFFER_DISCOUNT":
        logger.warning(
            "intent_override_applied",
            original_intent="OFFER_DISCOUNT",
            override_intent="OFFER_PAUSE",
            days_inactive=days_inactive,
            reason="inactive_user_discount_guard",
        )
        classification["intent"] = "OFFER_PAUSE"
        classification["suggested_action"] = {
            "type": "pause",
            "pause_duration_months": PAUSE_MAX_MONTHS,
            "discount_percent": None,
            "discount_duration_months": None,
            "target_plan_name": None,
            "target_plan_price_usd": None,
            "trial_extension_days": None,
            "onboarding_url": None,
        }
        intent = "OFFER_PAUSE"
        action = classification["suggested_action"]

    # 3. Enforce pause duration cap
    if intent == "OFFER_PAUSE" or action.get("type") == "pause":
        cap = action.get("pause_duration_months") or PAUSE_MAX_MONTHS
        if cap > PAUSE_MAX_MONTHS:
            logger.warning(
                "pause_duration_capped",
                original=cap,
                cap=PAUSE_MAX_MONTHS,
            )
            action["pause_duration_months"] = PAUSE_MAX_MONTHS

    # 4. Tenant DB truth overrides for OFFER_DOWNSELL
    if intent == "OFFER_DOWNSELL" and tenant is not None:
        classification["suggested_action"] = {
            "type": "downsell",
            "pause_duration_months": None,
            "discount_percent": None,
            "discount_duration_months": None,
            "target_plan_name": tenant.lite_plan_name or "Lite Plan",
            "target_plan_price_usd": (
                float(tenant.lite_plan_price_usd)
                if tenant.lite_plan_price_usd is not None
                else None
            ),
            "trial_extension_days": None,
            "onboarding_url": None,
        }

    # 5. Tenant DB truth overrides for OFFER_TRIAL_EXTENSION
    if intent == "OFFER_TRIAL_EXTENSION":
        max_days = tenant.max_trial_extension_days if tenant is not None else 21
        raw_days = action.get("trial_extension_days")
        clamped_days = min(max(int(raw_days) if raw_days is not None else 14, 7), max_days)
        classification["suggested_action"] = {
            "type": "trial_extension",
            "pause_duration_months": None,
            "discount_percent": None,
            "discount_duration_months": None,
            "target_plan_name": None,
            "target_plan_price_usd": None,
            "trial_extension_days": clamped_days,
            "onboarding_url": (
                tenant.onboarding_url if tenant is not None else action.get("onboarding_url")
            ),
        }

    return raw


def _parse_classification(raw_classification: dict) -> IntentClassification:
    """Parse and validate Gemini's classification dict into our Pydantic schema."""
    action_data = raw_classification.get("suggested_action", {})
    suggested_action = SuggestedAction(
        type=action_data["type"],
        pause_duration_months=action_data.get("pause_duration_months"),
        discount_percent=action_data.get("discount_percent"),
        discount_duration_months=action_data.get("discount_duration_months"),
        target_plan_name=action_data.get("target_plan_name"),
        target_plan_price_usd=action_data.get("target_plan_price_usd"),
        trial_extension_days=action_data.get("trial_extension_days"),
        onboarding_url=action_data.get("onboarding_url"),
    )
    return IntentClassification(
        intent=ChurnIntent(raw_classification["intent"]),
        confidence=float(raw_classification["confidence"]),
        churn_reason_summary=raw_classification["churn_reason_summary"][:500],
        suggested_action=suggested_action,
    )


async def call_gemini(
    telemetry: dict,
    conversation_history: list[dict[str, str]],
    force_classify: bool = False,
    tenant: Tenant | None = None,
) -> tuple[str, bool, IntentClassification | None, dict]:
    """Call Gemini with conversation history and return structured output.

    Args:
        telemetry: Subscriber context dict from telemetry.build_telemetry_context().
        conversation_history: List of previous messages (role + content).
        force_classify: If True, append a force-classify instruction (5-exchange cap).
        tenant: Optional Tenant ORM record for server-side truth overrides.

    Returns:
        Tuple of (ai_message, intent_classified, classification_or_none, raw_gemini_response)

    Raises:
        GeminiFallbackError: If Gemini is unavailable or returns unparseable output.
    """
    system_prompt = _build_system_prompt(telemetry, tenant=tenant)

    if force_classify:
        system_prompt += (
            "\n\n[SYSTEM OVERRIDE: Maximum exchanges reached. You MUST classify now. "
            "Set ready_to_classify=true and provide your best classification based on "
            "the conversation so far.]"
        )

    messages = _build_gemini_messages(conversation_history)

    config = genai_types.GenerateContentConfig(
        system_instruction=system_prompt,
        response_mime_type="application/json",
        response_schema=GEMINI_RESPONSE_SCHEMA,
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

    # Apply deterministic server-side guardrails and Tenant DB truth overrides
    raw = _apply_server_side_overrides(raw, telemetry["days_inactive"], tenant=tenant)

    ai_message: str = raw.get("ai_message", "")
    ready: bool = raw.get("ready_to_classify", False)

    classification: IntentClassification | None = None
    if ready and raw.get("classification"):
        try:
            classification = _parse_classification(raw["classification"])
            if classification.confidence < 0.6 and not force_classify:
                logger.info(
                    "classification_deferred_low_confidence",
                    confidence=classification.confidence,
                )
                ready = False
                classification = None
        except Exception as exc:
            logger.error("classification_parse_error", error=str(exc), raw=raw)
            ready = False

    logger.info(
        "gemini_response",
        ready_to_classify=ready,
        intent=classification.intent if classification else None,
        confidence=classification.confidence if classification else None,
        days_inactive=telemetry["days_inactive"],
    )

    return ai_message, ready, classification, raw


class GeminiFallbackError(Exception):
    """Raised when Gemini is unavailable or returns unparseable output."""
