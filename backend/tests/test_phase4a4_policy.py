"""Phase 4A.4 tests — Per-tenant Offer Policy isolation, cross-tenant security,
decoupled churn_reason classification, ambiguity gating, and deterministic routing.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import uuid

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy.sql.elements import BooleanClauseList, BinaryExpression

from app.database import get_db
from app.main import app
from app.models.session import ChurnSession, SessionMessage
from app.models.tenant import Tenant
from app.schemas.intent import ChurnIntent, ChurnReason
from app.schemas.policy import (
    DiscountPolicy,
    PausePolicy,
    TenantOfferPolicy,
    TrialExtensionPolicy,
)
from app.services import gemini, telemetry
from app.utils.security import hash_api_key

KEY_TENANT_A = "churn-rescue-tenant-a-key"
KEY_TENANT_B = "churn-rescue-tenant-b-key"


def _make_tenant(
    *,
    company_name: str = "Acme Alpha",
    raw_key: str = KEY_TENANT_A,
    offer_policy: dict | None = None,
    lite_price_id: str | None = "price_1LiteAlpha",
    lite_plan_name: str | None = "Lite Plan",
    lite_plan_price_usd: Decimal | None = Decimal("29.00"),
    onboarding_url: str | None = "https://cal.com/alpha/onboarding",
    max_trial_extension_days: int = 21,
) -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        company_name=company_name,
        api_key_hash=hash_api_key(raw_key),
        allowed_origins=["http://localhost:3000"],
        stripe_connect=False,
        lite_price_id=lite_price_id,
        lite_plan_name=lite_plan_name,
        lite_plan_price_usd=lite_plan_price_usd,
        onboarding_url=onboarding_url,
        max_trial_extension_days=max_trial_extension_days,
        offer_policy={} if offer_policy is None else offer_policy,
    )


def _make_session(
    *,
    tenant_id: uuid.UUID,
    intent: str | None = None,
    status: str = "ACTIVE",
    days_inactive: int = 3,
    subscription_status: str = "active",
    exchange_count: int = 0,
    suggested_action: dict | None = None,
    alternative_offer: dict | None = None,
) -> ChurnSession:
    session_id = uuid.uuid4()
    now = datetime.now(tz=timezone.utc)
    messages = [
        SessionMessage(
            id=uuid.uuid4(),
            session_id=session_id,
            role="assistant",
            content="Opening prompt",
            gemini_raw=None,
            created_at=now - timedelta(seconds=20),
        )
    ]
    if intent is not None:
        classification_raw: dict = {
            "intent": intent,
            "confidence": 0.92,
            "churn_reason_summary": "Subscriber test reason",
            "suggested_action": suggested_action or {"type": "cancel"},
        }
        if alternative_offer is not None:
            classification_raw["alternative_offer"] = alternative_offer
        messages.append(
            SessionMessage(
                id=uuid.uuid4(),
                session_id=session_id,
                role="assistant",
                content="Classified offer message",
                gemini_raw={
                    "ai_message": "Classified offer message",
                    "ready_to_classify": True,
                    "classification": classification_raw,
                },
                created_at=now - timedelta(seconds=10),
            )
        )

    return ChurnSession(
        id=session_id,
        tenant_id=tenant_id,
        stripe_customer_id="cus_PolicyTest01",
        stripe_subscription_id=None,
        subscription_tier="team",
        subscription_status=subscription_status,
        last_active_date=(now - timedelta(days=days_inactive)).date(),
        monthly_spend_usd=149.0,
        days_inactive=days_inactive,
        custom_context={},
        intent=intent,
        status=status,
        exchange_count=exchange_count,
        expires_at=now + timedelta(minutes=15),
        messages=messages,
    )


def _extract_equality_filters(expr: object) -> dict[str, object]:
    """Extract column_name -> bound value pairs from a SQLAlchemy WHERE expression."""
    filters: dict[str, object] = {}
    if isinstance(expr, BooleanClauseList):
        for clause in expr.clauses:
            filters.update(_extract_equality_filters(clause))
    elif isinstance(expr, BinaryExpression):
        left_key = getattr(expr.left, "key", None)
        right_val = getattr(expr.right, "value", None)
        if left_key is not None:
            filters[left_key] = right_val
    return filters


class _MultiTenantFakeDb:
    """In-memory AsyncSession honoring BOTH session_id and tenant_id WHERE predicates."""

    def __init__(self, tenants: list[Tenant], sessions: list[ChurnSession] | None = None):
        self.tenants = list(tenants)
        self.sessions = list(sessions or [])
        self.added: list[object] = []

    async def execute(self, statement):
        sql = str(statement)
        if "FROM tenants" in sql:
            return SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=lambda: self.tenants)
            )
        if "FROM saved_attributions" in sql:
            return SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=lambda: [])
            )

        filters = _extract_equality_filters(getattr(statement, "whereclause", None))
        target_id = filters.get("id")
        target_tenant_id = filters.get("tenant_id")

        matched = None
        for sess in self.sessions:
            if target_id is not None and sess.id != target_id:
                continue
            if target_tenant_id is not None and sess.tenant_id != target_tenant_id:
                continue
            matched = sess
            break

        return SimpleNamespace(scalar_one_or_none=lambda: matched)

    def add(self, obj: object) -> None:
        self.added.append(obj)
        if isinstance(obj, ChurnSession):
            if getattr(obj, "id", None) is None:
                obj.id = uuid.uuid4()
            if obj not in self.sessions:
                self.sessions.append(obj)

    async def flush(self) -> None:
        for obj in self.added:
            if getattr(obj, "id", None) is None:
                obj.id = uuid.uuid4()

    async def commit(self) -> None:
        return None

    async def refresh(self, _obj: object) -> None:
        return None


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 1. TenantOfferPolicy Schema Validation & Backward Compatibility
# ---------------------------------------------------------------------------
def test_tenant_offer_policy_defaults_and_strict_bounds():
    default_policy = TenantOfferPolicy.from_tenant(_make_tenant(offer_policy={}))
    assert default_policy.allowed_intents == [
        ChurnIntent.OFFER_PAUSE,
        ChurnIntent.OFFER_DISCOUNT,
        ChurnIntent.OFFER_DOWNSELL,
        ChurnIntent.OFFER_TRIAL_EXTENSION,
    ]
    assert default_policy.allow_alternative_offer is True
    assert default_policy.pause.max_months == 3
    assert default_policy.discount.max_percent == 30
    assert default_policy.discount.max_months == 3
    assert default_policy.trial_extension.min_days == 7
    assert default_policy.trial_extension.max_days == 21

    # Invalid discount percent (1..4 rejected under strict schema)
    with pytest.raises(ValidationError):
        DiscountPolicy(max_percent=3, max_months=2)

    # Invalid trial extension range (max_days < min_days)
    with pytest.raises(ValidationError):
        TrialExtensionPolicy(min_days=14, max_days=10)

    # Invalid pause cap > 3
    with pytest.raises(ValidationError):
        PausePolicy(max_months=4)

    # Missing lite_price_id excludes OFFER_DOWNSELL from effective_allowed_intents
    assert ChurnIntent.OFFER_DOWNSELL not in default_policy.effective_allowed_intents(
        has_lite_price=False
    )
    assert ChurnIntent.OFFER_DOWNSELL in default_policy.effective_allowed_intents(
        has_lite_price=True
    )


# ---------------------------------------------------------------------------
# 2. Dynamic response_schema & System Prompt Policy Constraints
# ---------------------------------------------------------------------------
def test_dynamic_schema_and_prompt_constrain_to_tenant_policy():
    tenant_pause_only = _make_tenant(
        company_name="PauseOnly Co",
        offer_policy={
            "allowed_intents": ["OFFER_PAUSE"],
            "allow_alternative_offer": False,
            "pause": {"max_months": 2},
        },
    )
    policy_a = TenantOfferPolicy.from_tenant(tenant_pause_only)
    schema_a = gemini._build_gemini_response_schema(policy_a, has_lite_price=True)

    cls_props_a = schema_a["properties"]["classification"]["properties"]
    assert schema_a["properties"]["churn_reason"]["enum"] == [r.value for r in ChurnReason]
    assert cls_props_a["intent"]["enum"] == ["OFFER_PAUSE", "PROCESS_CANCEL"]
    assert cls_props_a["suggested_action"]["properties"]["type"]["enum"] == [
        "pause",
        "cancel",
    ]
    assert (
        cls_props_a["suggested_action"]["properties"]["pause_duration_months"]["maximum"]
        == 2
    )
    assert "alternative_offer" not in cls_props_a

    prompt_a = gemini._build_system_prompt(
        {
            "stripe_customer_id": "cus_Schema1",
            "subscription_tier": "Pro",
            "subscription_status": "active",
            "monthly_spend_usd": 99.0,
            "last_active_date": "2026-12-01",
            "days_inactive": 4,
            "custom_context": None,
        },
        tenant=tenant_pause_only,
        policy=policy_a,
    )
    assert "Allowed Retention Offers: OFFER_PAUSE" in prompt_a
    assert "OFFER_DISCOUNT, OFFER_DOWNSELL, OFFER_TRIAL_EXTENSION" in prompt_a
    assert "Pause caps: max 2 months." in prompt_a


# ---------------------------------------------------------------------------
# 3. Business A vs Business B Isolation + Copy Rewrite on Overridden Offers
# ---------------------------------------------------------------------------
def test_business_a_vs_business_b_same_reason_routes_differently():
    # Active subscriber citing pure price objection
    raw_gemini_price = {
        "ai_message": "I can give you 25% off for 2 months or switch you to Lite.",
        "ready_to_classify": True,
        "churn_reason": "PRICE_OBJECTION",
        "classification": {
            "intent": "OFFER_DISCOUNT",
            "confidence": 0.94,
            "churn_reason_summary": "Citing price is too high",
            "suggested_action": {
                "type": "discount",
                "discount_percent": 25,
                "discount_duration_months": 2,
            },
            "alternative_offer": {
                "intent": "OFFER_DOWNSELL",
                "suggested_action": {"type": "downsell"},
            },
        },
    }

    # Business A: Pause-only (discounts + downsell disabled)
    tenant_a = _make_tenant(
        company_name="Business A",
        offer_policy={
            "allowed_intents": ["OFFER_PAUSE"],
            "allow_alternative_offer": False,
            "pause": {"max_months": 2},
        },
    )
    routed_a = gemini.route_policy_offers(
        json.loads(json.dumps(raw_gemini_price)),
        days_inactive=3,
        tenant=tenant_a,
    )
    assert routed_a["classification"]["intent"] == "PROCESS_CANCEL"
    assert routed_a["classification"]["alternative_offer"] is None
    assert "25%" not in routed_a["ai_message"]
    assert "Lite" not in routed_a["ai_message"]

    # Business B: No discounts, Downsell + Pause enabled
    tenant_b = _make_tenant(
        company_name="Business B",
        lite_price_id="price_1LiteB",
        lite_plan_name="Starter Lite",
        lite_plan_price_usd=Decimal("19.00"),
        offer_policy={
            "allowed_intents": ["OFFER_DOWNSELL", "OFFER_PAUSE"],
            "allow_alternative_offer": True,
        },
    )
    routed_b = gemini.route_policy_offers(
        json.loads(json.dumps(raw_gemini_price)),
        days_inactive=3,
        tenant=tenant_b,
    )
    assert routed_b["classification"]["intent"] == "OFFER_DOWNSELL"
    assert routed_b["classification"]["suggested_action"]["target_plan_name"] == "Starter Lite"
    assert routed_b["classification"]["suggested_action"]["target_plan_price_usd"] == 19.0
    assert routed_b["classification"]["alternative_offer"] is None
    assert "25%" not in routed_b["ai_message"]
    assert "Starter Lite" in routed_b["ai_message"]

    # Business C: Discounts enabled with strict 15% / 1mo cap + single-offer mode
    tenant_c = _make_tenant(
        company_name="Business C",
        offer_policy={
            "allowed_intents": ["OFFER_DISCOUNT", "OFFER_DOWNSELL"],
            "allow_alternative_offer": False,
            "discount": {"max_percent": 15, "max_months": 1},
        },
    )
    routed_c = gemini.route_policy_offers(
        json.loads(json.dumps(raw_gemini_price)),
        days_inactive=3,
        tenant=tenant_c,
    )
    assert routed_c["classification"]["intent"] == "OFFER_DISCOUNT"
    assert routed_c["classification"]["suggested_action"]["discount_percent"] == 15
    assert routed_c["classification"]["suggested_action"]["discount_duration_months"] == 1
    assert routed_c["classification"]["alternative_offer"] is None
    assert "15%" in routed_c["ai_message"]
    assert "25%" not in routed_c["ai_message"]


# ---------------------------------------------------------------------------
# 4. Ambiguity Gate (< 0.75 or AMBIGUOUS) + Force Classify + >14d Discount Guard
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_ambiguity_gate_and_inactive_discount_prohibition(monkeypatch):
    tenant = _make_tenant()
    session = _make_session(tenant_id=tenant.id, days_inactive=20, exchange_count=1)
    fake_db = _MultiTenantFakeDb([tenant], [session])
    app.dependency_overrides[get_db] = lambda: fake_db

    # Pre-cap: low confidence 0.70 defers classification cleanly
    low_conf_payload = {
        "ai_message": "Here is 20% off!",
        "ready_to_classify": True,
        "churn_reason": "PRICE_OBJECTION",
        "classification": {
            "intent": "OFFER_DISCOUNT",
            "confidence": 0.70,
            "churn_reason_summary": "Unsure",
            "suggested_action": {"type": "discount", "discount_percent": 20, "discount_duration_months": 2},
        },
    }
    monkeypatch.setattr(
        gemini._client.models,
        "generate_content",
        lambda **_kw: SimpleNamespace(text=json.dumps(low_conf_payload)),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp_defer = await client.post(
            f"/api/session/{session.id}/message",
            headers={"X-Api-Key": KEY_TENANT_A},
            json={"user_message": "Not sure yet, maybe later"},
        )

    assert resp_defer.status_code == 200
    body_defer = resp_defer.json()
    assert body_defer["intent_classified"] is False
    assert body_defer["classification"] is None
    assert body_defer["session_status"] == "ACTIVE"
    assert "20%" not in body_defer["ai_message"]
    assert session.intent is None

    # Inactive >14d with high-confidence PRICE_OBJECTION prohibits discount -> Pause
    session_inactive = _make_session(tenant_id=tenant.id, days_inactive=21, exchange_count=2)
    fake_db_inactive = _MultiTenantFakeDb([tenant], [session_inactive])
    app.dependency_overrides[get_db] = lambda: fake_db_inactive

    high_conf_price = {
        "ai_message": "Take 20% off!",
        "ready_to_classify": True,
        "churn_reason": "PRICE_OBJECTION",
        "classification": {
            "intent": "OFFER_DISCOUNT",
            "confidence": 0.91,
            "churn_reason_summary": "Price objection from inactive subscriber",
            "suggested_action": {"type": "discount", "discount_percent": 20, "discount_duration_months": 2},
        },
    }
    monkeypatch.setattr(
        gemini._client.models,
        "generate_content",
        lambda **_kw: SimpleNamespace(text=json.dumps(high_conf_price)),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp_inactive = await client.post(
            f"/api/session/{session_inactive.id}/message",
            headers={"X-Api-Key": KEY_TENANT_A},
            json={"user_message": "It is too pricey right now"},
        )

    assert resp_inactive.status_code == 200
    body_inactive = resp_inactive.json()
    assert body_inactive["intent_classified"] is True
    assert body_inactive["classification"]["intent"] == "OFFER_PAUSE"
    assert "20%" not in body_inactive["ai_message"]


# ---------------------------------------------------------------------------
# 5. Cross-Tenant Session Isolation (404 across /message, /resolve, /expire)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_cross_tenant_session_isolation_returns_404(monkeypatch):
    tenant_a = _make_tenant(company_name="Tenant A", raw_key=KEY_TENANT_A)
    tenant_b = _make_tenant(company_name="Tenant B", raw_key=KEY_TENANT_B)
    session_a = _make_session(
        tenant_id=tenant_a.id,
        intent="OFFER_PAUSE",
        status="PENDING_USER_DECISION",
        suggested_action={"type": "pause", "pause_duration_months": 3},
    )
    fake_db = _MultiTenantFakeDb([tenant_a, tenant_b], [session_a])
    app.dependency_overrides[get_db] = lambda: fake_db

    gemini_mock = AsyncMock()
    monkeypatch.setattr(gemini._client.models, "generate_content", gemini_mock)

    with (
        patch("app.services.stripe_engine.stripe.Subscription.list_async", AsyncMock()) as mock_list,
        patch("app.services.stripe_engine.stripe.Subscription.modify_async", AsyncMock()) as mock_modify,
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            r_msg = await client.post(
                f"/api/session/{session_a.id}/message",
                headers={"X-Api-Key": KEY_TENANT_B},
                json={"user_message": "Trying cross-tenant access"},
            )
            r_res = await client.post(
                f"/api/session/{session_a.id}/resolve",
                headers={"X-Api-Key": KEY_TENANT_B},
                json={"user_decision": "ACCEPT"},
            )
            r_exp = await client.post(
                f"/api/session/{session_a.id}/expire",
                headers={"X-Api-Key": KEY_TENANT_B},
            )

    assert r_msg.status_code == 404
    assert r_res.status_code == 404
    assert r_exp.status_code == 404
    gemini_mock.assert_not_called()
    mock_list.assert_not_awaited()
    mock_modify.assert_not_awaited()
    assert session_a.status == "PENDING_USER_DECISION"


# ---------------------------------------------------------------------------
# 6. Pre-Stripe /resolve Policy Re-Verification (400 without Stripe call)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_resolve_blocks_disallowed_offer_under_updated_tenant_policy():
    tenant = _make_tenant(
        offer_policy={
            "allowed_intents": ["OFFER_PAUSE"],
            "allow_alternative_offer": False,
        }
    )
    session = _make_session(
        tenant_id=tenant.id,
        intent="OFFER_DISCOUNT",
        status="PENDING_USER_DECISION",
        suggested_action={"type": "discount", "discount_percent": 20, "discount_duration_months": 2},
    )
    fake_db = _MultiTenantFakeDb([tenant], [session])
    app.dependency_overrides[get_db] = lambda: fake_db

    with (
        patch("app.services.stripe_engine.stripe.Subscription.list_async", AsyncMock()) as mock_list,
        patch("app.services.stripe_engine.stripe.Coupon.create_async", AsyncMock()) as mock_coupon,
        patch("app.services.stripe_engine.stripe.Subscription.modify_async", AsyncMock()) as mock_modify,
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{session.id}/resolve",
                headers={"X-Api-Key": KEY_TENANT_A},
                json={"user_decision": "ACCEPT"},
            )

    assert resp.status_code == 400
    assert resp.json()["detail"] == "Selected offer is not enabled for this tenant."
    mock_list.assert_not_awaited()
    mock_coupon.assert_not_awaited()
    mock_modify.assert_not_awaited()


# ---------------------------------------------------------------------------
# 7. Turn-1 Policy Alignment (telemetry.build_opening_message + /start)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_turn1_opening_message_respects_tenant_offer_policy():
    # Direct unit checks
    assert (
        telemetry.build_opening_message(
            subscription_tier="Pro Plan",
            subscription_status="trialing",
            days_inactive=2,
            allowed_intents={ChurnIntent.OFFER_PAUSE},
        )
        == "Before you cancel your Pro Plan, what's the main reason it's no longer working for you?"
    )
    assert (
        telemetry.build_opening_message(
            subscription_tier="Pro Plan",
            subscription_status="active",
            days_inactive=20,
            custom_context={"usage_note": "Low seats"},
            allowed_intents={ChurnIntent.OFFER_PAUSE},
        )
        == "I noticed you haven't logged in for a few weeks—are you wrapping up a project, taking a break, or running into something we can help with?"
    )

    # HTTP /start check with Pause-Only tenant + trialing subscriber + usage_note
    tenant = _make_tenant(
        offer_policy={"allowed_intents": ["OFFER_PAUSE"]},
    )
    fake_db = _MultiTenantFakeDb([tenant], [])
    app.dependency_overrides[get_db] = lambda: fake_db

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": KEY_TENANT_A},
            json={
                "stripe_customer_id": "cus_PolicyTurn1",
                "subscription_tier": "Enterprise",
                "subscription_status": "trialing",
                "last_active_date": date.today().isoformat(),
                "monthly_spend_usd": 299.0,
                "custom_context": {"usage_note": "Using 10% quota"},
            },
        )

    assert resp.status_code == 201
    msg = resp.json()["ai_message"]
    assert "still on your trial" not in msg
    assert "only using part" not in msg
    assert "Before you cancel your Enterprise" in msg


# ---------------------------------------------------------------------------
# 8. Deterministic Matrix Coverage (Setup Blocker, Pause, Low Usage, Hard Cancel)
# ---------------------------------------------------------------------------
def test_setup_blocker_temporary_break_low_usage_and_hard_cancel_policy_routing():
    # SETUP_BLOCKER: clamps trial extension between min_days=10 and max_days=14,
    # strips alternative_offer, and enforces onboarding_url DB override
    tenant_trial = _make_tenant(
        onboarding_url="https://cal.com/acme/vip-onboarding",
        max_trial_extension_days=21,
        offer_policy={
            "allowed_intents": ["OFFER_TRIAL_EXTENSION", "OFFER_PAUSE"],
            "allow_alternative_offer": True,
            "trial_extension": {"min_days": 10, "max_days": 14},
        },
    )
    routed_trial = gemini.route_policy_offers(
        {
            "ai_message": "Extend for 30 days or pause.",
            "ready_to_classify": True,
            "churn_reason": "SETUP_BLOCKER",
            "classification": {
                "intent": "OFFER_TRIAL_EXTENSION",
                "confidence": 0.90,
                "churn_reason_summary": "Needs setup help",
                "suggested_action": {
                    "type": "trial_extension",
                    "trial_extension_days": 30,
                    "onboarding_url": "https://evil.example.com",
                },
                "alternative_offer": {
                    "intent": "OFFER_PAUSE",
                    "suggested_action": {"type": "pause", "pause_duration_months": 2},
                },
            },
        },
        days_inactive=1,
        tenant=tenant_trial,
    )
    assert routed_trial["classification"]["intent"] == "OFFER_TRIAL_EXTENSION"
    assert routed_trial["classification"]["suggested_action"]["trial_extension_days"] == 14
    assert (
        routed_trial["classification"]["suggested_action"]["onboarding_url"]
        == "https://cal.com/acme/vip-onboarding"
    )
    assert routed_trial["classification"]["alternative_offer"] is None
    assert "14 days" in routed_trial["ai_message"]
    for banned in ("downsell", "churn", "retention offer", "telemetry"):
        assert banned not in routed_trial["ai_message"].lower()

    # SETUP_BLOCKER with trial disabled -> falls back to OFFER_PAUSE (if enabled)
    tenant_no_trial = _make_tenant(
        offer_policy={"allowed_intents": ["OFFER_PAUSE"], "pause": {"max_months": 1}}
    )
    routed_trial_fallback = gemini.route_policy_offers(
        {
            "ai_message": "Here is a 14 day extension.",
            "ready_to_classify": True,
            "churn_reason": "SETUP_BLOCKER",
            "classification": {
                "intent": "OFFER_TRIAL_EXTENSION",
                "confidence": 0.90,
                "churn_reason_summary": "Needs setup help",
                "suggested_action": {"type": "trial_extension", "trial_extension_days": 14},
            },
        },
        days_inactive=1,
        tenant=tenant_no_trial,
    )
    assert routed_trial_fallback["classification"]["intent"] == "OFFER_PAUSE"
    assert routed_trial_fallback["classification"]["suggested_action"]["pause_duration_months"] == 1

    # TEMPORARY_BREAK with pause.max_months=1 + Lite alternative enabled
    tenant_break = _make_tenant(
        offer_policy={
            "allowed_intents": ["OFFER_PAUSE", "OFFER_DOWNSELL"],
            "allow_alternative_offer": True,
            "pause": {"max_months": 1},
        }
    )
    routed_break = gemini.route_policy_offers(
        {
            "ai_message": "Pause for 3 months or try Lite.",
            "ready_to_classify": True,
            "churn_reason": "TEMPORARY_BREAK",
            "classification": {
                "intent": "OFFER_PAUSE",
                "confidence": 0.92,
                "churn_reason_summary": "Seasonal hiatus",
                "suggested_action": {"type": "pause", "pause_duration_months": 3},
                "alternative_offer": {
                    "intent": "OFFER_DOWNSELL",
                    "suggested_action": {"type": "downsell"},
                },
            },
        },
        days_inactive=10,
        tenant=tenant_break,
    )
    assert routed_break["classification"]["intent"] == "OFFER_PAUSE"
    assert routed_break["classification"]["suggested_action"]["pause_duration_months"] == 1
    assert routed_break["classification"]["alternative_offer"]["intent"] == "OFFER_DOWNSELL"
    assert "1 month" in routed_break["ai_message"]

    # LOW_USAGE with downsell disabled routes >14d inactive to OFFER_PAUSE
    tenant_pause_fallback = _make_tenant(
        offer_policy={"allowed_intents": ["OFFER_PAUSE", "OFFER_DISCOUNT"]}
    )
    routed_low_inactive = gemini.route_policy_offers(
        {
            "ai_message": "Try Lite.",
            "ready_to_classify": True,
            "churn_reason": "LOW_USAGE",
            "classification": {
                "intent": "OFFER_DOWNSELL",
                "confidence": 0.88,
                "churn_reason_summary": "Low seat usage",
                "suggested_action": {"type": "downsell"},
            },
        },
        days_inactive=20,
        tenant=tenant_pause_fallback,
    )
    assert routed_low_inactive["classification"]["intent"] == "OFFER_PAUSE"

    # HARD_CANCEL always cancels with alternative_offer=None
    routed_hard = gemini.route_policy_offers(
        {
            "ai_message": "You can pause instead.",
            "ready_to_classify": True,
            "churn_reason": "HARD_CANCEL",
            "classification": {
                "intent": "PROCESS_CANCEL",
                "confidence": 0.99,
                "churn_reason_summary": "Closing business",
                "suggested_action": {"type": "cancel"},
                "alternative_offer": {
                    "intent": "OFFER_PAUSE",
                    "suggested_action": {"type": "pause", "pause_duration_months": 1},
                },
            },
        },
        days_inactive=1,
        tenant=tenant_break,
    )
    assert routed_hard["classification"]["intent"] == "PROCESS_CANCEL"
    assert routed_hard["classification"]["alternative_offer"] is None


# ---------------------------------------------------------------------------
# 9. AMBIGUOUS Reason Deferral, Max-Exchange Force Classify & Live Schema Capture
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_ambiguous_reason_and_dynamic_schema_passed_on_message(monkeypatch):
    tenant = _make_tenant(
        offer_policy={
            "allowed_intents": ["OFFER_PAUSE", "OFFER_DOWNSELL"],
            "allow_alternative_offer": True,
            "pause": {"max_months": 2},
        }
    )
    session_pre = _make_session(tenant_id=tenant.id, days_inactive=18, exchange_count=1)
    fake_db = _MultiTenantFakeDb([tenant], [session_pre])
    app.dependency_overrides[get_db] = lambda: fake_db

    captured_schemas: list[dict] = []

    def _fake_generate_content(**kwargs):
        config = kwargs.get("config")
        if config and getattr(config, "response_schema", None):
            captured_schemas.append(config.response_schema)
        return SimpleNamespace(
            text=json.dumps(
                {
                    "ai_message": "Want 20% off?",
                    "ready_to_classify": True,
                    "churn_reason": "AMBIGUOUS",
                    "classification": {
                        "intent": "OFFER_PAUSE",
                        "confidence": 0.85,
                        "churn_reason_summary": "Still unclear",
                        "suggested_action": {"type": "pause", "pause_duration_months": 2},
                    },
                }
            )
        )

    monkeypatch.setattr(gemini._client.models, "generate_content", _fake_generate_content)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp_pre = await client.post(
            f"/api/session/{session_pre.id}/message",
            headers={"X-Api-Key": KEY_TENANT_A},
            json={"user_message": "Not sure yet"},
        )

    assert resp_pre.status_code == 200
    assert resp_pre.json()["intent_classified"] is False
    assert resp_pre.json()["classification"] is None
    assert "20%" not in resp_pre.json()["ai_message"]

    # Confirm Gemini actually received the dynamic schema without OFFER_DISCOUNT/TRIAL
    assert len(captured_schemas) == 1
    cls_props = captured_schemas[0]["properties"]["classification"]["properties"]
    assert cls_props["intent"]["enum"] == [
        "OFFER_PAUSE",
        "OFFER_DOWNSELL",
        "PROCESS_CANCEL",
    ]
    assert cls_props["alternative_offer"]["properties"]["intent"]["enum"] == [
        "OFFER_PAUSE",
        "OFFER_DOWNSELL",
    ]

    # At exchange_count=4 (MAX_EXCHANGES - 1), AMBIGUOUS routes deterministically instead of looping
    session_cap = _make_session(tenant_id=tenant.id, days_inactive=18, exchange_count=4)
    app.dependency_overrides[get_db] = lambda: _MultiTenantFakeDb([tenant], [session_cap])

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp_cap = await client.post(
            f"/api/session/{session_cap.id}/message",
            headers={"X-Api-Key": KEY_TENANT_A},
            json={"user_message": "Still not sure"},
        )

    assert resp_cap.status_code == 200
    body_cap = resp_cap.json()
    assert body_cap["intent_classified"] is True
    assert body_cap["classification"]["intent"] == "OFFER_PAUSE"

