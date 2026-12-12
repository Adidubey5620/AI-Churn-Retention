"""Phase 4A tests — Offer 2 (Downsell), Offer 3 (Trial Extension), truth overrides, & fallbacks."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import stripe

from app.database import get_db
from app.main import app
from app.models.tenant import Tenant
from app.services import gemini, stripe_engine, telemetry
from app.utils.security import hash_api_key

TEST_RAW_KEY = "test-phase4a-key-12345"


def _make_tenant(
    *,
    lite_price_id: str | None = "price_1LiteABC",
    lite_plan_name: str | None = "Lite Plan",
    lite_plan_price_usd: Decimal | None = Decimal("29.00"),
    onboarding_url: str | None = "https://cal.com/acme-analytics/onboarding",
    max_trial_extension_days: int = 21,
) -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        company_name="Acme Analytics",
        api_key_hash=hash_api_key(TEST_RAW_KEY),
        allowed_origins=["http://localhost:3000"],
        lite_price_id=lite_price_id,
        lite_plan_name=lite_plan_name,
        lite_plan_price_usd=lite_plan_price_usd,
        onboarding_url=onboarding_url,
        max_trial_extension_days=max_trial_extension_days,
    )


def _make_subscription(
    *,
    sub_id: str = "sub_test4a123",
    status: str = "active",
    price_id: str = "price_pro_149",
    item_id: str = "si_item_1",
    unit_amount: int = 14900,
    trial_end: int | None = None,
) -> dict[str, object]:
    """Build a dict-like subscription matching Stripe v17 Subscription behavior."""
    return {
        "id": sub_id,
        "status": status,
        "trial_end": trial_end,
        "items": {
            "data": [
                {
                    "id": item_id,
                    "quantity": 1,
                    "price": {
                        "id": price_id,
                        "unit_amount": unit_amount,
                    },
                }
            ]
        },
    }


def _make_session_obj(
    *,
    tenant_id: uuid.UUID,
    intent: str | None = "OFFER_DOWNSELL",
    suggested_action: dict[str, object] | None = None,
    alternative_offer: dict[str, object] | None = None,
    status: str = "PENDING_USER_DECISION",
    subscription_status: str | None = "active",
    days_inactive: int = 3,
) -> SimpleNamespace:
    now = datetime.now(tz=timezone.utc)
    messages: list[SimpleNamespace] = []
    if suggested_action is not None:
        classification_payload: dict[str, object] = {
            "intent": intent,
            "suggested_action": suggested_action,
        }
        if alternative_offer is not None:
            classification_payload["alternative_offer"] = alternative_offer
        messages.append(
            SimpleNamespace(
                role="assistant",
                content="Let's find a better fit for your team.",
                gemini_raw={
                    "classification": classification_payload,
                },
                created_at=now,
            )
        )
    return SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        stripe_customer_id="cus_phase4aTest1",
        stripe_subscription_id=None,
        subscription_tier="team",
        subscription_status=subscription_status,
        last_active_date=date.today() - timedelta(days=days_inactive),
        monthly_spend_usd=Decimal("149.00"),
        days_inactive=days_inactive,
        custom_context=None,
        intent=intent,
        confidence=0.92 if intent else None,
        churn_reason_summary="Underutilized quota" if intent else None,
        user_decision=None,
        outcome=None,
        stripe_action_taken=None,
        stripe_error_log=None,
        status=status,
        exchange_count=1 if intent else 0,
        expires_at=now + timedelta(minutes=15),
        messages=messages,
    )


class _FakeListResult:
    def __init__(self, items: list[object]) -> None:
        self._items = items

    def scalars(self) -> _FakeListResult:
        return self

    def all(self) -> list[object]:
        return self._items


class _FakeScalarResult:
    def __init__(self, item: object | None) -> None:
        self._item = item

    def scalar_one_or_none(self) -> object | None:
        return self._item


class _FakeDb:
    def __init__(self, tenants: list[Tenant], session_obj: object | None = None) -> None:
        self._tenants = tenants
        self._session_obj = session_obj
        self.added: list[object] = []
        self.commits = 0

    async def execute(self, stmt: object) -> object:
        sql = str(stmt)
        if "FROM tenants" in sql:
            return _FakeListResult(list(self._tenants))
        if "FROM saved_attributions" in sql:
            return _FakeListResult([])
        return _FakeScalarResult(self._session_obj)

    def add(self, obj: object) -> None:
        if getattr(obj, "id", None) is None:
            setattr(obj, "id", uuid.uuid4())
        self.added.append(obj)

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        self.commits += 1

    async def refresh(self, _obj: object) -> None:
        pass


@pytest.fixture(autouse=True)
def _cleanup_and_reset_limiter():
    if hasattr(app.state, "limiter"):
        app.state.limiter.reset()
    yield
    app.dependency_overrides.clear()
    if hasattr(app.state, "limiter"):
        app.state.limiter.reset()


# ---------------------------------------------------------------------------
# 1. OFFER_DOWNSELL ACCEPT
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_offer_downsell_accept_switches_price_with_no_proration():
    tenant = _make_tenant()
    session = _make_session_obj(
        tenant_id=tenant.id,
        intent="OFFER_DOWNSELL",
        suggested_action={
            "type": "downsell",
            "target_plan_name": "Lite Plan",
            "target_plan_price_usd": 29.0,
        },
    )
    app.dependency_overrides[get_db] = lambda: _FakeDb([tenant], session)

    active_sub = _make_subscription(
        sub_id="sub_downsell1",
        status="active",
        price_id="price_pro_149",
        item_id="si_pro_999",
    )

    with (
        patch(
            "app.services.stripe_engine.stripe.Subscription.list_async",
            AsyncMock(return_value=SimpleNamespace(data=[active_sub])),
        ),
        patch(
            "app.services.stripe_engine.stripe.Subscription.retrieve_async",
            AsyncMock(return_value=active_sub),
        ) as mock_retrieve,
        patch(
            "app.services.stripe_engine.stripe.Subscription.modify_async",
            AsyncMock(return_value={"id": "sub_downsell1"}),
        ) as mock_modify,
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{session.id}/resolve",
                headers={"X-Api-Key": TEST_RAW_KEY},
                json={"user_decision": "ACCEPT"},
            )

    assert resp.status_code == 200
    body = resp.json()
    assert body["outcome"] == "DOWNGRADED"
    assert body["stripe_action_taken"] == "switch_price"
    assert body["stripe_subscription_id"] == "sub_downsell1"
    assert body["session_status"] == "COMPLETED"
    assert session.status == "COMPLETED"
    assert session.outcome == "DOWNGRADED"

    mock_retrieve.assert_awaited_once_with("sub_downsell1")
    mock_modify.assert_awaited_once_with(
        "sub_downsell1",
        items=[{"id": "si_pro_999", "price": "price_1LiteABC"}],
        proration_behavior="none",
        idempotency_key=f"{session.id}:downsell",
    )


# ---------------------------------------------------------------------------
# 2. OFFER_DOWNSELL DECLINE
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_offer_downsell_decline_cancels_at_period_end():
    tenant = _make_tenant()
    session = _make_session_obj(
        tenant_id=tenant.id,
        intent="OFFER_DOWNSELL",
        suggested_action={
            "type": "downsell",
            "target_plan_name": "Lite Plan",
            "target_plan_price_usd": 29.0,
        },
    )
    app.dependency_overrides[get_db] = lambda: _FakeDb([tenant], session)

    active_sub = _make_subscription(sub_id="sub_decline1", status="active")

    with (
        patch(
            "app.services.stripe_engine.stripe.Subscription.list_async",
            AsyncMock(return_value=SimpleNamespace(data=[active_sub])),
        ),
        patch(
            "app.services.stripe_engine.stripe.Subscription.modify_async",
            AsyncMock(return_value={"id": "sub_decline1"}),
        ) as mock_modify,
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{session.id}/resolve",
                headers={"X-Api-Key": TEST_RAW_KEY},
                json={"user_decision": "DECLINE"},
            )

    assert resp.status_code == 200
    body = resp.json()
    assert body["outcome"] == "CANCELLED"
    assert body["stripe_action_taken"] == "cancel_at_period_end"
    assert body["session_status"] == "COMPLETED"

    mock_modify.assert_awaited_once_with(
        "sub_decline1",
        cancel_at_period_end=True,
        idempotency_key=f"{session.id}:cancel",
    )


# ---------------------------------------------------------------------------
# 3. AlreadyOnLitePlanError -> HTTP 409 Conflict (NO fallback cancel)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_already_on_lite_plan_returns_409_and_does_not_cancel():
    tenant = _make_tenant(lite_price_id="price_1LiteABC")
    session = _make_session_obj(
        tenant_id=tenant.id,
        intent="OFFER_DOWNSELL",
        suggested_action={
            "type": "downsell",
            "target_plan_name": "Lite Plan",
            "target_plan_price_usd": 29.0,
        },
    )
    app.dependency_overrides[get_db] = lambda: _FakeDb([tenant], session)

    already_lite_sub = _make_subscription(
        sub_id="sub_alreadyLite1",
        status="active",
        price_id="price_1LiteABC",
        item_id="si_lite_1",
    )

    with (
        patch(
            "app.services.stripe_engine.stripe.Subscription.list_async",
            AsyncMock(return_value=SimpleNamespace(data=[already_lite_sub])),
        ),
        patch(
            "app.services.stripe_engine.stripe.Subscription.retrieve_async",
            AsyncMock(return_value=already_lite_sub),
        ),
        patch(
            "app.services.stripe_engine.stripe.Subscription.modify_async",
            AsyncMock(),
        ) as mock_modify,
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{session.id}/resolve",
                headers={"X-Api-Key": TEST_RAW_KEY},
                json={"user_decision": "ACCEPT"},
            )

    assert resp.status_code == 409
    assert "already on the Lite plan" in resp.json()["detail"]
    mock_modify.assert_not_awaited()
    assert session.status == "PENDING_USER_DECISION"


# ---------------------------------------------------------------------------
# 4. OFFER_TRIAL_EXTENSION ACCEPT on a trialing subscription
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_offer_trial_extension_accept_on_trialing_sub():
    tenant = _make_tenant(
        onboarding_url="https://cal.com/acme-analytics/onboarding",
        max_trial_extension_days=21,
    )
    session = _make_session_obj(
        tenant_id=tenant.id,
        intent="OFFER_TRIAL_EXTENSION",
        subscription_status="trialing",
        suggested_action={
            "type": "trial_extension",
            "trial_extension_days": 14,
            "onboarding_url": "https://cal.com/acme-analytics/onboarding",
        },
    )
    app.dependency_overrides[get_db] = lambda: _FakeDb([tenant], session)

    future_trial_end = int(datetime.now(tz=timezone.utc).timestamp()) + (5 * 86400)
    trialing_sub = _make_subscription(
        sub_id="sub_trialing1",
        status="trialing",
        trial_end=future_trial_end,
    )

    with (
        patch(
            "app.services.stripe_engine.stripe.Subscription.list_async",
            AsyncMock(return_value=SimpleNamespace(data=[trialing_sub])),
        ) as mock_list,
        patch(
            "app.services.stripe_engine.stripe.Subscription.retrieve_async",
            AsyncMock(return_value=trialing_sub),
        ),
        patch(
            "app.services.stripe_engine.stripe.Subscription.modify_async",
            AsyncMock(return_value={"id": "sub_trialing1"}),
        ) as mock_modify,
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{session.id}/resolve",
                headers={"X-Api-Key": TEST_RAW_KEY},
                json={"user_decision": "ACCEPT"},
            )

    assert resp.status_code == 200
    body = resp.json()
    assert body["outcome"] == "TRIAL_EXTENDED"
    assert body["stripe_action_taken"] == "extend_trial"
    assert body["stripe_subscription_id"] == "sub_trialing1"
    assert body["onboarding_url"] == "https://cal.com/acme-analytics/onboarding"
    assert body["session_status"] == "COMPLETED"

    mock_list.assert_awaited_once_with(
        customer="cus_phase4aTest1",
        status="all",
        limit=10,
    )
    mock_modify.assert_awaited_once_with(
        "sub_trialing1",
        trial_end=future_trial_end + (14 * 86400),
        proration_behavior="none",
        idempotency_key=f"{session.id}:trial_extension",
    )


# ---------------------------------------------------------------------------
# 5. Tenant Truth Overrides, Decimal -> float strict cast, & Missing Lite Fallback
# ---------------------------------------------------------------------------
def test_tenant_truth_overrides_and_decimal_to_float_under_strict_mode():
    tenant = _make_tenant(
        lite_price_id="price_1RealLite",
        lite_plan_name="Acme Lite",
        lite_plan_price_usd=Decimal("29.00"),
        onboarding_url="https://cal.com/acme/setup",
        max_trial_extension_days=21,
    )

    # 5a. Downsell: LLM hallucinates wrong name & price -> Tenant DB overrides + Decimal -> float
    raw_downsell = {
        "ai_message": "Try our lighter tier.",
        "ready_to_classify": True,
        "classification": {
            "intent": "OFFER_DOWNSELL",
            "confidence": 0.9,
            "churn_reason_summary": "Unused seats",
            "suggested_action": {
                "type": "downsell",
                "target_plan_name": "Hallucinated Free Tier",
                "target_plan_price_usd": 1.0,
            },
        },
    }
    overridden = gemini._apply_server_side_overrides(raw_downsell, days_inactive=2, tenant=tenant)
    parsed = gemini._parse_classification(overridden["classification"])
    assert parsed is not None
    assert parsed.intent == "OFFER_DOWNSELL"
    assert parsed.suggested_action.target_plan_name == "Acme Lite"
    assert parsed.suggested_action.target_plan_price_usd == 29.0
    assert isinstance(parsed.suggested_action.target_plan_price_usd, float)

    # 5b. Trial extension: clamps trial_extension_days to [7, tenant.max_trial_extension_days] and overrides URL
    raw_trial_high = {
        "ai_message": "Let's extend your trial.",
        "ready_to_classify": True,
        "classification": {
            "intent": "OFFER_TRIAL_EXTENSION",
            "confidence": 0.88,
            "churn_reason_summary": "Needs setup help",
            "suggested_action": {
                "type": "trial_extension",
                "trial_extension_days": 90,
                "onboarding_url": "https://evil.example.com/phish",
            },
        },
    }
    overridden_high = gemini._apply_server_side_overrides(raw_trial_high, days_inactive=1, tenant=tenant)
    parsed_high = gemini._parse_classification(overridden_high["classification"])
    assert parsed_high is not None
    assert parsed_high.suggested_action.trial_extension_days == 21
    assert parsed_high.suggested_action.onboarding_url == "https://cal.com/acme/setup"

    raw_trial_low = {
        "ai_message": "Let's extend your trial.",
        "ready_to_classify": True,
        "classification": {
            "intent": "OFFER_TRIAL_EXTENSION",
            "confidence": 0.88,
            "churn_reason_summary": "Needs setup help",
            "suggested_action": {
                "type": "trial_extension",
                "trial_extension_days": 2,
                "onboarding_url": None,
            },
        },
    }
    overridden_low = gemini._apply_server_side_overrides(raw_trial_low, days_inactive=1, tenant=tenant)
    parsed_low = gemini._parse_classification(overridden_low["classification"])
    assert parsed_low is not None
    assert parsed_low.suggested_action.trial_extension_days == 7
    assert parsed_low.suggested_action.onboarding_url == "https://cal.com/acme/setup"


def test_missing_lite_price_id_falls_back_deterministically():
    tenant_no_lite = _make_tenant(lite_price_id=None, lite_plan_name=None, lite_plan_price_usd=None)

    def _raw_downsell() -> dict:
        return {
            "ai_message": "How about a smaller tier?",
            "ready_to_classify": True,
            "classification": {
                "intent": "OFFER_DOWNSELL",
                "confidence": 0.9,
                "churn_reason_summary": "Too many seats",
                "suggested_action": {
                    "type": "downsell",
                    "target_plan_name": "Lite",
                    "target_plan_price_usd": 19.0,
                },
            },
        }

    # Inactive (>14d) -> OFFER_PAUSE (2 months)
    fb_inactive = gemini._apply_server_side_overrides(_raw_downsell(), days_inactive=20, tenant=tenant_no_lite)
    cls_inactive = gemini._parse_classification(fb_inactive["classification"])
    assert cls_inactive is not None
    assert cls_inactive.intent == "OFFER_PAUSE"
    assert cls_inactive.suggested_action.type == "pause"
    assert cls_inactive.suggested_action.pause_duration_months == 2

    # Active (<=14d) -> OFFER_DISCOUNT (20% for 2 months)
    fb_active = gemini._apply_server_side_overrides(_raw_downsell(), days_inactive=3, tenant=tenant_no_lite)
    cls_active = gemini._parse_classification(fb_active["classification"])
    assert cls_active is not None
    assert cls_active.intent == "OFFER_DISCOUNT"
    assert cls_active.suggested_action.type == "discount"
    assert cls_active.suggested_action.discount_percent == 20
    assert cls_active.suggested_action.discount_duration_months == 2


@pytest.mark.asyncio
async def test_start_persists_subscription_status_and_message_passes_tenant(monkeypatch):
    tenant = _make_tenant()
    fake_db = _FakeDb([tenant])
    app.dependency_overrides[get_db] = lambda: fake_db

    llm_response = {
        "ai_message": "We can switch you to Lite.",
        "ready_to_classify": True,
        "classification": {
            "intent": "OFFER_DOWNSELL",
            "confidence": 0.95,
            "churn_reason_summary": "Only using basic charts",
            "suggested_action": {
                "type": "downsell",
                "target_plan_name": "Wrong Name",
                "target_plan_price_usd": 5.0,
            },
        },
    }

    monkeypatch.setattr(
        gemini._client.models,
        "generate_content",
        lambda **_kw: SimpleNamespace(text=json.dumps({"ai_message": "Quick setup check?", "ready_to_classify": False, "classification": None})),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        start_resp = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": TEST_RAW_KEY},
            json={
                "stripe_customer_id": "cus_trialUser99",
                "subscription_tier": "team",
                "subscription_status": "trialing",
                "last_active_date": date.today().isoformat(),
                "monthly_spend_usd": 149.0,
            },
        )
    assert start_resp.status_code == 201
    created_session = fake_db.added[0]
    assert getattr(created_session, "subscription_status") == "trialing"

    # Now verify /message flows through Gemini truth overrides using Tenant
    session = _make_session_obj(
        tenant_id=tenant.id,
        intent=None,
        status="ACTIVE",
        subscription_status="active",
        days_inactive=2,
    )
    app.dependency_overrides[get_db] = lambda: _FakeDb([tenant], session)
    monkeypatch.setattr(
        gemini._client.models,
        "generate_content",
        lambda **_kw: SimpleNamespace(text=json.dumps(llm_response)),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        msg_resp = await client.post(
            f"/api/session/{session.id}/message",
            headers={"X-Api-Key": TEST_RAW_KEY},
            json={"user_message": "We barely use 10% of the seats."},
        )

    assert msg_resp.status_code == 200
    msg_body = msg_resp.json()
    assert msg_body["classification"]["intent"] == "OFFER_DOWNSELL"
    assert msg_body["classification"]["suggested_action"]["target_plan_name"] == "Lite Plan"
    assert msg_body["classification"]["suggested_action"]["target_plan_price_usd"] == 29.0


# ---------------------------------------------------------------------------
# 6. Inactive User (>14d) with OFFER_DOWNSELL is NOT overridden to OFFER_PAUSE
# ---------------------------------------------------------------------------
def test_inactive_user_downsell_and_trial_extension_not_overridden_to_pause():
    tenant = _make_tenant()

    raw_downsell = {
        "ai_message": "Switch to Lite instead?",
        "ready_to_classify": True,
        "classification": {
            "intent": "OFFER_DOWNSELL",
            "confidence": 0.91,
            "churn_reason_summary": "Wasted Pro seats",
            "suggested_action": {
                "type": "downsell",
                "target_plan_name": "Lite Plan",
                "target_plan_price_usd": 29.0,
            },
        },
    }
    res_downsell = gemini._apply_server_side_overrides(raw_downsell, days_inactive=25, tenant=tenant)
    assert res_downsell["classification"]["intent"] == "OFFER_DOWNSELL"

    raw_trial = {
        "ai_message": "Extend your setup trial?",
        "ready_to_classify": True,
        "classification": {
            "intent": "OFFER_TRIAL_EXTENSION",
            "confidence": 0.89,
            "churn_reason_summary": "Blocked during onboarding",
            "suggested_action": {
                "type": "trial_extension",
                "trial_extension_days": 14,
                "onboarding_url": "https://cal.com/acme-analytics/onboarding",
            },
        },
    }
    res_trial = gemini._apply_server_side_overrides(raw_trial, days_inactive=25, tenant=tenant)
    assert res_trial["classification"]["intent"] == "OFFER_TRIAL_EXTENSION"

    # Contrast: OFFER_DISCOUNT >14d inactive STILL converts to OFFER_PAUSE
    raw_discount = {
        "ai_message": "Here is 20% off.",
        "ready_to_classify": True,
        "classification": {
            "intent": "OFFER_DISCOUNT",
            "confidence": 0.85,
            "churn_reason_summary": "Too expensive",
            "suggested_action": {
                "type": "discount",
                "discount_percent": 20,
                "discount_duration_months": 2,
            },
        },
    }
    res_discount = gemini._apply_server_side_overrides(raw_discount, days_inactive=25, tenant=tenant)
    assert res_discount["classification"]["intent"] == "OFFER_PAUSE"


# ---------------------------------------------------------------------------
# 7. Terminal Stripe 5xx Failure -> 1 retry (2s sleep) + Mandatory Fallback Cancel
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_downsell_5xx_retries_once_then_mandatory_fallback_cancel():
    tenant = _make_tenant()
    session = _make_session_obj(
        tenant_id=tenant.id,
        intent="OFFER_DOWNSELL",
        suggested_action={
            "type": "downsell",
            "target_plan_name": "Lite Plan",
            "target_plan_price_usd": 29.0,
        },
    )
    app.dependency_overrides[get_db] = lambda: _FakeDb([tenant], session)

    active_sub = _make_subscription(sub_id="sub_5xxDownsell", status="active")
    err_500 = stripe.APIError(message="Stripe downsell outage", http_status=500)

    # First two modify_async calls (downsell attempt + 1 retry) fail 500; 3rd call (fallback cancel) succeeds
    mock_modify = AsyncMock(side_effect=[err_500, err_500, {"id": "sub_5xxDownsell"}])

    with (
        patch(
            "app.services.stripe_engine.stripe.Subscription.list_async",
            AsyncMock(return_value=SimpleNamespace(data=[active_sub])),
        ),
        patch(
            "app.services.stripe_engine.stripe.Subscription.retrieve_async",
            AsyncMock(return_value=active_sub),
        ),
        patch("app.services.stripe_engine.stripe.Subscription.modify_async", mock_modify),
        patch("app.services.stripe_engine.asyncio.sleep", AsyncMock()) as mock_sleep,
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{session.id}/resolve",
                headers={"X-Api-Key": TEST_RAW_KEY},
                json={"user_decision": "ACCEPT"},
            )

    assert resp.status_code == 200
    body = resp.json()
    assert body["outcome"] == "CANCELLED"
    assert body["stripe_action_taken"] == "fallback_cancel_at_period_end"
    assert body["session_status"] == "STRIPE_ERROR"
    assert session.status == "STRIPE_ERROR"
    assert session.stripe_error_log is not None
    assert "downsell" in str(session.stripe_error_log)
    mock_sleep.assert_awaited_once_with(2)
    assert mock_modify.await_count == 3
    assert mock_modify.await_args_list[-1].kwargs["cancel_at_period_end"] is True


@pytest.mark.asyncio
async def test_trial_extension_5xx_retries_once_then_mandatory_fallback_cancel():
    tenant = _make_tenant()
    session = _make_session_obj(
        tenant_id=tenant.id,
        intent="OFFER_TRIAL_EXTENSION",
        subscription_status="trialing",
        suggested_action={
            "type": "trial_extension",
            "trial_extension_days": 14,
            "onboarding_url": "https://cal.com/acme-analytics/onboarding",
        },
    )
    app.dependency_overrides[get_db] = lambda: _FakeDb([tenant], session)

    trialing_sub = _make_subscription(sub_id="sub_5xxTrial", status="trialing")
    err_500 = stripe.APIError(message="Stripe trial outage", http_status=500)

    mock_modify = AsyncMock(side_effect=[err_500, err_500, {"id": "sub_5xxTrial"}])

    with (
        patch(
            "app.services.stripe_engine.stripe.Subscription.list_async",
            AsyncMock(return_value=SimpleNamespace(data=[trialing_sub])),
        ),
        patch(
            "app.services.stripe_engine.stripe.Subscription.retrieve_async",
            AsyncMock(return_value=trialing_sub),
        ),
        patch("app.services.stripe_engine.stripe.Subscription.modify_async", mock_modify),
        patch("app.services.stripe_engine.asyncio.sleep", AsyncMock()) as mock_sleep,
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{session.id}/resolve",
                headers={"X-Api-Key": TEST_RAW_KEY},
                json={"user_decision": "ACCEPT"},
            )

    assert resp.status_code == 200
    body = resp.json()
    assert body["outcome"] == "CANCELLED"
    assert body["stripe_action_taken"] == "fallback_cancel_at_period_end"
    assert body["session_status"] == "STRIPE_ERROR"
    assert session.status == "STRIPE_ERROR"
    assert session.stripe_error_log is not None
    mock_sleep.assert_awaited_once_with(2)
    assert mock_modify.await_count == 3
    assert mock_modify.await_args_list[-1].kwargs["cancel_at_period_end"] is True


# ---------------------------------------------------------------------------
# Phase 4A.1 Bounded Multi-Offer Engine Tests
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_resolve_selected_intent_accepts_alternative_offer_and_updates_session_intent():
    tenant = _make_tenant()
    session = _make_session_obj(
        tenant_id=tenant.id,
        intent="OFFER_PAUSE",
        suggested_action={"type": "pause", "pause_duration_months": 3},
        alternative_offer={
            "intent": "OFFER_DOWNSELL",
            "suggested_action": {
                "type": "downsell",
                "target_plan_name": "Lite Plan",
                "target_plan_price_usd": 29.0,
            },
        },
        days_inactive=20,
    )
    app.dependency_overrides[get_db] = lambda: _FakeDb([tenant], session)

    active_sub = _make_subscription(
        sub_id="sub_altDownsell1",
        status="active",
        price_id="price_pro_149",
        item_id="si_alt_1",
    )

    with (
        patch(
            "app.services.stripe_engine.stripe.Subscription.list_async",
            AsyncMock(return_value=SimpleNamespace(data=[active_sub])),
        ),
        patch(
            "app.services.stripe_engine.stripe.Subscription.retrieve_async",
            AsyncMock(return_value=active_sub),
        ),
        patch(
            "app.services.stripe_engine.stripe.Subscription.modify_async",
            AsyncMock(return_value={"id": "sub_altDownsell1"}),
        ) as mock_modify,
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{session.id}/resolve",
                headers={"X-Api-Key": TEST_RAW_KEY},
                json={
                    "user_decision": "ACCEPT",
                    "selected_intent": "OFFER_DOWNSELL",
                },
            )

    assert resp.status_code == 200
    body = resp.json()
    assert body["outcome"] == "DOWNGRADED"
    assert body["stripe_action_taken"] == "switch_price"
    assert body["stripe_subscription_id"] == "sub_altDownsell1"
    assert body["session_status"] == "COMPLETED"
    assert session.intent == "OFFER_DOWNSELL"
    assert session.outcome == "DOWNGRADED"
    mock_modify.assert_awaited_once_with(
        "sub_altDownsell1",
        items=[{"id": "si_alt_1", "price": "price_1LiteABC"}],
        proration_behavior="none",
        idempotency_key=f"{session.id}:downsell",
    )


@pytest.mark.asyncio
async def test_resolve_tampered_selected_intent_returns_400_without_stripe_call():
    tenant = _make_tenant()
    session = _make_session_obj(
        tenant_id=tenant.id,
        intent="OFFER_PAUSE",
        suggested_action={"type": "pause", "pause_duration_months": 3},
        alternative_offer={
            "intent": "OFFER_DOWNSELL",
            "suggested_action": {
                "type": "downsell",
                "target_plan_name": "Lite Plan",
                "target_plan_price_usd": 29.0,
            },
        },
    )
    app.dependency_overrides[get_db] = lambda: _FakeDb([tenant], session)

    with (
        patch(
            "app.services.stripe_engine.stripe.Subscription.list_async",
            AsyncMock(),
        ) as mock_list,
        patch(
            "app.services.stripe_engine.stripe.Subscription.modify_async",
            AsyncMock(),
        ) as mock_modify,
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{session.id}/resolve",
                headers={"X-Api-Key": TEST_RAW_KEY},
                json={
                    "user_decision": "ACCEPT",
                    "selected_intent": "OFFER_DISCOUNT",
                },
            )

    assert resp.status_code == 400
    assert resp.json()["detail"] == "Selected offer was not offered in this session."
    mock_list.assert_not_awaited()
    mock_modify.assert_not_awaited()
    assert session.status == "PENDING_USER_DECISION"


def test_dual_slot_server_overrides_and_drop_rules():
    tenant = _make_tenant(
        lite_price_id="price_1RealLite",
        lite_plan_name="Acme Lite",
        lite_plan_price_usd=Decimal("29.00"),
        onboarding_url="https://cal.com/acme/setup",
        max_trial_extension_days=21,
    )

    # 1. Overwrites alternative_offer price/name from Tenant (Decimal -> float)
    raw_with_alt_downsell = {
        "ai_message": "You can pause for 3 months or switch to Lite.",
        "ready_to_classify": True,
        "classification": {
            "intent": "OFFER_PAUSE",
            "confidence": 0.92,
            "churn_reason_summary": "Finished current project",
            "suggested_action": {
                "type": "pause",
                "pause_duration_months": 3,
            },
            "alternative_offer": {
                "intent": "OFFER_DOWNSELL",
                "suggested_action": {
                    "type": "downsell",
                    "target_plan_name": "Hallucinated Tier",
                    "target_plan_price_usd": 0.99,
                },
            },
        },
    }
    res_alt = gemini._apply_server_side_overrides(
        raw_with_alt_downsell, days_inactive=10, tenant=tenant
    )
    parsed_alt = gemini._parse_classification(res_alt["classification"])
    assert parsed_alt.alternative_offer is not None
    assert parsed_alt.alternative_offer.intent == "OFFER_DOWNSELL"
    assert parsed_alt.alternative_offer.suggested_action.target_plan_name == "Acme Lite"
    assert parsed_alt.alternative_offer.suggested_action.target_plan_price_usd == 29.0
    assert isinstance(
        parsed_alt.alternative_offer.suggested_action.target_plan_price_usd, float
    )

    # 2. Deduplication after fallback: lite_price_id is None + >14d inactive ->
    #    alt OFFER_DOWNSELL falls back to OFFER_PAUSE -> matches primary OFFER_PAUSE -> dropped
    tenant_no_lite = _make_tenant(lite_price_id=None, lite_plan_name=None, lite_plan_price_usd=None)
    res_dedup = gemini._apply_server_side_overrides(
        {
            "ai_message": "Pause for 3 months.",
            "ready_to_classify": True,
            "classification": {
                "intent": "OFFER_PAUSE",
                "confidence": 0.9,
                "churn_reason_summary": "Done with project",
                "suggested_action": {"type": "pause", "pause_duration_months": 3},
                "alternative_offer": {
                    "intent": "OFFER_DOWNSELL",
                    "suggested_action": {"type": "downsell", "target_plan_price_usd": 15.0},
                },
            },
        },
        days_inactive=20,
        tenant=tenant_no_lite,
    )
    parsed_dedup = gemini._parse_classification(res_dedup["classification"])
    assert parsed_dedup.intent == "OFFER_PAUSE"
    assert parsed_dedup.alternative_offer is None

    # 3. Strips OFFER_DISCOUNT from alternative_offer when days_inactive > 14
    res_strip_discount = gemini._apply_server_side_overrides(
        {
            "ai_message": "Switch to Lite.",
            "ready_to_classify": True,
            "classification": {
                "intent": "OFFER_DOWNSELL",
                "confidence": 0.9,
                "churn_reason_summary": "Wasted tokens",
                "suggested_action": {"type": "downsell"},
                "alternative_offer": {
                    "intent": "OFFER_DISCOUNT",
                    "suggested_action": {
                        "type": "discount",
                        "discount_percent": 20,
                        "discount_duration_months": 2,
                    },
                },
            },
        },
        days_inactive=20,
        tenant=tenant,
    )
    parsed_strip = gemini._parse_classification(res_strip_discount["classification"])
    assert parsed_strip.intent == "OFFER_DOWNSELL"
    assert parsed_strip.alternative_offer is None

    # 4. Drops alternative_offer when primary is PROCESS_CANCEL
    res_cancel_primary = gemini._apply_server_side_overrides(
        {
            "ai_message": "Sorry to see you go.",
            "ready_to_classify": True,
            "classification": {
                "intent": "PROCESS_CANCEL",
                "confidence": 0.98,
                "churn_reason_summary": "Company shut down",
                "suggested_action": {"type": "cancel"},
                "alternative_offer": {
                    "intent": "OFFER_PAUSE",
                    "suggested_action": {"type": "pause", "pause_duration_months": 2},
                },
            },
        },
        days_inactive=2,
        tenant=tenant,
    )
    parsed_cancel = gemini._parse_classification(res_cancel_primary["classification"])
    assert parsed_cancel.intent == "PROCESS_CANCEL"
    assert parsed_cancel.alternative_offer is None


def test_build_system_prompt_contains_pause_first_and_banned_jargon_rules():
    tenant = _make_tenant()
    telemetry = {
        "stripe_customer_id": "cus_promptTest1",
        "subscription_tier": "team",
        "subscription_status": "active",
        "monthly_spend_usd": 149.0,
        "last_active_date": "2026-12-01",
        "days_inactive": 9,
        "custom_context": None,
    }
    prompt = gemini._build_system_prompt(telemetry, tenant=tenant)
    assert "Zero current need (finished project" in prompt
    assert "Primary OFFER_PAUSE" in prompt
    assert 'NEVER say "downsell", "churn"' in prompt
    assert '"retention offer"' in prompt
    assert '"telemetry"' in prompt


@pytest.mark.asyncio
async def test_message_persists_sanitized_alternative_offer_into_gemini_raw(monkeypatch):
    tenant = _make_tenant(
        lite_price_id="price_1RealLite",
        lite_plan_name="Lite Plan",
        lite_plan_price_usd=Decimal("29.00"),
    )
    session = _make_session_obj(
        tenant_id=tenant.id,
        intent=None,
        status="ACTIVE",
        days_inactive=5,
    )
    fake_db = _FakeDb([tenant], session)
    app.dependency_overrides[get_db] = lambda: fake_db

    llm_payload = {
        "ai_message": "You can pause your plan or switch to Lite.",
        "ready_to_classify": True,
        "classification": {
            "intent": "OFFER_PAUSE",
            "confidence": 0.93,
            "churn_reason_summary": "Finished current project",
            "suggested_action": {"type": "pause", "pause_duration_months": 3},
            "alternative_offer": {
                "intent": "OFFER_DOWNSELL",
                "suggested_action": {
                    "type": "downsell",
                    "target_plan_name": "Wrong LLM Name",
                    "target_plan_price_usd": 1.0,
                },
            },
        },
    }
    monkeypatch.setattr(
        gemini._client.models,
        "generate_content",
        lambda **_kw: SimpleNamespace(text=json.dumps(llm_payload)),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            f"/api/session/{session.id}/message",
            headers={"X-Api-Key": TEST_RAW_KEY},
            json={"user_message": "Our project wrapped up for the quarter."},
        )

    assert resp.status_code == 200
    body = resp.json()
    alt = body["classification"]["alternative_offer"]
    assert alt["intent"] == "OFFER_DOWNSELL"
    assert alt["suggested_action"]["target_plan_name"] == "Lite Plan"
    assert alt["suggested_action"]["target_plan_price_usd"] == 29.0

    assistant_msg = fake_db.added[-1]
    stored_alt = assistant_msg.gemini_raw["classification"]["alternative_offer"]
    assert stored_alt["suggested_action"]["target_plan_name"] == "Lite Plan"
    assert stored_alt["suggested_action"]["target_plan_price_usd"] == 29.0


# ---------------------------------------------------------------------------
# Phase 4A.2 Deterministic Turn-1 Greeting & UTC Parity Tests
# ---------------------------------------------------------------------------
def test_build_opening_message_branches_priority_and_fallbacks():
    # 1. Trialing takes highest precedence over usage_note and days_inactive > 14
    msg_trial = telemetry.build_opening_message(
        subscription_tier="Team Plan",
        subscription_status="  TRIALING ",
        days_inactive=25,
        custom_context={"usage_note": "Using 18% of quota"},
    )
    assert (
        msg_trial
        == "I noticed you're still on your trial—did you run into a setup blocker, or do you just need a bit more time to evaluate?"
    )

    # 2. Non-empty trimmed usage_note overrides days_inactive > 14
    msg_usage = telemetry.build_opening_message(
        subscription_tier="Team Plan",
        subscription_status="active",
        days_inactive=25,
        custom_context={"usage_note": "  Using 18% of monthly token quota  "},
    )
    assert (
        msg_usage
        == "I noticed you're only using part of your current plan—are you looking to cut down unused capacity, or did something else change?"
    )

    # 3. Whitespace usage_note falls through to days_inactive > 14
    msg_inactive = telemetry.build_opening_message(
        subscription_tier="Team Plan",
        subscription_status="active",
        days_inactive=15,
        custom_context={"usage_note": "   "},
    )
    assert (
        msg_inactive
        == "I noticed you haven't logged in for a few weeks—are you wrapping up a project, taking a break, or running into something we can help with?"
    )

    # 4a. Default active user (boundary days_inactive == 14 does not hit > 14)
    msg_default = telemetry.build_opening_message(
        subscription_tier="  Pro Plan  ",
        subscription_status="active",
        days_inactive=14,
        custom_context=None,
    )
    assert (
        msg_default
        == "Before you cancel your Pro Plan, what's the main reason it's no longer working for you?"
    )

    # 4b. Blank or None subscription_tier falls back to "subscription"
    assert (
        telemetry.build_opening_message(
            subscription_tier="   ",
            subscription_status=None,
            days_inactive=2,
            custom_context=None,
        )
        == "Before you cancel your subscription, what's the main reason it's no longer working for you?"
    )
    assert (
        telemetry.build_opening_message(
            subscription_tier=None,
            subscription_status=None,
            days_inactive=None,
            custom_context=None,
        )
        == "Before you cancel your subscription, what's the main reason it's no longer working for you?"
    )


def test_calculate_days_inactive_clamps_future_date_under_utc():
    utc_today = datetime.now(tz=timezone.utc).date()
    assert telemetry.calculate_days_inactive(utc_today + timedelta(days=3)) == 0
    assert telemetry.calculate_days_inactive(utc_today) == 0
    assert telemetry.calculate_days_inactive(utc_today - timedelta(days=5)) == 5


@pytest.mark.asyncio
async def test_session_start_is_deterministic_and_never_calls_gemini():
    tenant = _make_tenant()
    fake_db = _FakeDb([tenant])
    app.dependency_overrides[get_db] = lambda: fake_db

    utc_today = datetime.now(tz=timezone.utc).date()

    with (
        patch(
            "app.api.session.call_gemini",
            AsyncMock(side_effect=AssertionError("Gemini must not be called on /start")),
        ) as mock_call_gemini,
        patch.object(
            gemini._client.models,
            "generate_content",
            side_effect=AssertionError("Gemini must not be called on /start"),
        ) as mock_generate,
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/session/start",
                headers={"X-Api-Key": TEST_RAW_KEY},
                json={
                    "stripe_customer_id": "cus_instantTurn1",
                    "subscription_tier": "team",
                    "subscription_status": "active",
                    "last_active_date": (utc_today - timedelta(days=21)).isoformat(),
                    "monthly_spend_usd": 149.0,
                    "custom_context": {
                        "usage_note": "Using 18% of monthly token quota"
                    },
                },
            )

    expected_msg = (
        "I noticed you're only using part of your current plan—are you "
        "looking to cut down unused capacity, or did something else change?"
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["ai_message"] == expected_msg
    assert body["session_status"] == "ACTIVE"
    assert body["exchange_count"] == 0
    assert body["max_exchanges"] == 5

    assert mock_call_gemini.await_count == 0
    assert mock_generate.call_count == 0

    created_session = fake_db.added[0]
    created_opening_msg = fake_db.added[1]
    assert created_session.days_inactive == 21
    assert created_opening_msg.role == "assistant"
    assert created_opening_msg.content == expected_msg
    assert created_opening_msg.gemini_raw is None
