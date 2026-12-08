"""Gemini LLM integration — intent classification and conversational responses.

Uses Gemini's response_schema for guaranteed structured output.
All classification results are validated through Pydantic schemas.

Inactive threshold: 14 days (B2B ghosting signal).
Pause cap: 3 months.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from google import genai
from google.genai import types as genai_types
import structlog

from app.config import settings
from app.schemas.intent import ChurnIntent
from app.schemas.session import IntentClassification, SuggestedAction
from app.services.telemetry import INACTIVE_THRESHOLD_DAYS, PAUSE_MAX_MONTHS

logger = structlog.get_logger(__name__)

# Configure Gemini client once at module load
_client = genai.Client(api_key=settings.GEMINI_API_KEY)

MODEL_NAME = "gemini-3.5-flash-lite"
FALLBACK_MODEL_NAME = "gemini-3.5-flash"
GEMINI_TIMEOUT_SECONDS = 8

# ---------------------------------------------------------------------------
# Structured output schema for Gemini response_schema parameter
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
                    "enum": ["OFFER_PAUSE", "OFFER_DISCOUNT", "PROCESS_CANCEL"],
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
                            "enum": ["pause", "discount", "cancel"],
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


def _build_system_prompt(telemetry: dict) -> str:
    """Build the Gemini system prompt injected with subscriber telemetry."""
    custom_ctx_str = (
        json.dumps(telemetry["custom_context"], indent=2)
        if telemetry["custom_context"]
        else "None"
    )

    days_inactive = telemetry["days_inactive"]
    if days_inactive > INACTIVE_THRESHOLD_DAYS:
        opening_guidance = (
            f"The subscriber has not logged in for {days_inactive} days (> {INACTIVE_THRESHOLD_DAYS}-day "
            f"inactivity threshold). Ask empathetically about whether they found "
            f"time to set things up, or if the onboarding was too hard."
        )
        discount_rule = (
            f"HARD RULE: days_inactive ({days_inactive}) > {INACTIVE_THRESHOLD_DAYS}. "
            f"You MUST NOT classify as OFFER_DISCOUNT. Only OFFER_PAUSE or PROCESS_CANCEL."
        )
    elif days_inactive <= 7:
        opening_guidance = (
            f"The subscriber was active just {days_inactive} day(s) ago. "
            f"Ask what competitor or alternative they're considering, or what specific "
            f"feature is missing that is pushing them to leave."
        )
        discount_rule = (
            "Active user: OFFER_DISCOUNT is permitted if price is the stated primary reason."
        )
    else:
        opening_guidance = (
            f"The subscriber has been inactive for {days_inactive} days (between 7 and "
            f"{INACTIVE_THRESHOLD_DAYS} days). Ask generally what changed recently or what "
            f"got in the way of their usage."
        )
        discount_rule = (
            f"days_inactive ({days_inactive}) <= {INACTIVE_THRESHOLD_DAYS}. "
            f"OFFER_DISCOUNT is permitted only if price is the clearly stated primary reason."
        )

    return f"""You are a churn-prevention specialist for a B2B SaaS product. Your job is to
understand why a subscriber wants to cancel and classify their intent into one
of three categories so the system can take the appropriate billing action.

## Subscriber Context
- Stripe Customer ID: {telemetry['stripe_customer_id']}
- Subscription Tier: {telemetry['subscription_tier']}
- Monthly Spend: ${telemetry['monthly_spend_usd']:.2f}
- Last Active Date: {telemetry['last_active_date']}
- Days Since Last Active: {days_inactive}
- Custom Context: {custom_ctx_str}

## Opening Message Guidance
{opening_guidance}

## Classification Rules
1. Be empathetic, concise, and human. No corporate jargon.
2. Ask a maximum of 2 follow-up questions before classifying.
3. {discount_rule}
4. OFFER_DISCOUNT is only for users citing price as the PRIMARY reason AND who are active.
5. When you have enough information, classify and present the offer naturally in ai_message.
6. Discount caps: max 30% off, max 3 months duration.
7. Pause caps: max {PAUSE_MAX_MONTHS} months.
8. If confidence < 0.6, do NOT classify — ask a follow-up question instead.
9. Set ready_to_classify=false and omit classification when asking follow-ups.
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
) -> dict:
    """Apply server-side safety overrides to Gemini's raw classification.

    Critical: If Gemini classifies an inactive user as OFFER_DISCOUNT,
    override to OFFER_PAUSE. This is a double safety net beyond the prompt.
    """
    classification = raw.get("classification")
    if not classification:
        return raw

    if (
        days_inactive > INACTIVE_THRESHOLD_DAYS
        and classification.get("intent") == "OFFER_DISCOUNT"
    ):
        logger.warning(
            "intent_override_applied",
            original_intent="OFFER_DISCOUNT",
            override_intent="OFFER_PAUSE",
            days_inactive=days_inactive,
            reason="inactive_user_discount_guard",
        )
        classification["intent"] = "OFFER_PAUSE"
        # Adjust suggested_action to pause
        classification["suggested_action"] = {
            "type": "pause",
            "pause_duration_months": PAUSE_MAX_MONTHS,
            "discount_percent": None,
            "discount_duration_months": None,
        }

    # Enforce pause duration cap
    action = classification.get("suggested_action", {})
    if action.get("type") == "pause":
        cap = action.get("pause_duration_months") or PAUSE_MAX_MONTHS
        if cap > PAUSE_MAX_MONTHS:
            logger.warning(
                "pause_duration_capped",
                original=cap,
                cap=PAUSE_MAX_MONTHS,
            )
            action["pause_duration_months"] = PAUSE_MAX_MONTHS

    return raw


def _parse_classification(raw_classification: dict) -> IntentClassification:
    """Parse and validate Gemini's classification dict into our Pydantic schema."""
    action_data = raw_classification.get("suggested_action", {})
    suggested_action = SuggestedAction(
        type=action_data["type"],
        pause_duration_months=action_data.get("pause_duration_months"),
        discount_percent=action_data.get("discount_percent"),
        discount_duration_months=action_data.get("discount_duration_months"),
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
) -> tuple[str, bool, IntentClassification | None, dict]:
    """Call Gemini with conversation history and return structured output.

    Args:
        telemetry: Subscriber context dict from telemetry.build_telemetry_context().
        conversation_history: List of previous messages (role + content).
        force_classify: If True, append a force-classify instruction (5-exchange cap).

    Returns:
        Tuple of (ai_message, intent_classified, classification_or_none, raw_gemini_response)

    Raises:
        GeminiFallbackError: If Gemini is unavailable or returns unparseable output.
    """
    system_prompt = _build_system_prompt(telemetry)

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

    # Apply server-side overrides before parsing
    raw = _apply_server_side_overrides(raw, telemetry["days_inactive"])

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
            # If we can't parse the classification, treat as not ready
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
