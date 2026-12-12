"""Phase 2 Verification Checkpoint tests — Stripe Execution Engine & /resolve endpoint.

Covers all Phase 2 Verification Checkpoint items (Checks #1–#10 + mocked #11):
1. Subscription resolution (single active sub, highest-MRR multi-sub, no active sub)
2. Pause: ACCEPT -> pause_collection (behavior='void', resumes_at ~ N*30 days, capped at 3mo)
3. Pause: DECLINE -> cancel_at_period_end=True
4. Discount: ACCEPT -> Coupon.create_async + Subscription.modify_async(discounts=[{"coupon": ...}])
5. Discount: DECLINE -> cancel_at_period_end=True
6. Cancel: auto (PROCESS_CANCEL) -> cancel_at_period_end=True
7. Error: retry once with 2s async delay on Stripe 429 / 5xx
8. Error: mandatory fallback cancel_at_period_end when pause/discount fails after retry
9. Session status -> COMPLETED on success
10. Error status -> STRIPE_ERROR + stripe_error_log persisted in DB on failure
11. Guardrails: reject non-ACTIVE, expired, or unclassified sessions (4xx); idempotency keys
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import stripe

from app.database import get_db
from app.main import app
from app.models.tenant import Tenant
from app.services import stripe_engine
from app.utils.security import get_current_tenant


def _make_subscription(
    sub_id: str,
    *,
    unit_amount: int | None = 4900,
    quantity: int = 1,
    status: str = "active",
    use_legacy_plan: bool = False,
) -> SimpleNamespace:
    if use_legacy_plan:
        return SimpleNamespace(
            id=sub_id,
            status=status,
            items=SimpleNamespace(data=[]),
            plan=SimpleNamespace(amount=unit_amount),
            quantity=quantity,
        )
    return SimpleNamespace(
        id=sub_id,
        status=status,
        items=SimpleNamespace(
            data=[
                SimpleNamespace(
                    price=SimpleNamespace(unit_amount=unit_amount),
                    quantity=quantity,
                )
            ]
        ),
        plan=None,
        quantity=quantity,
    )


def _make_session(
    *,
    tenant_id: uuid.UUID,
    status: str = "PENDING_USER_DECISION",
    intent: str | None = "OFFER_PAUSE",
    expires_at: datetime | None = None,
    suggested_action: dict | None = None,
    stripe_subscription_id: str | None = None,
) -> SimpleNamespace:
    now = datetime.now(tz=timezone.utc)
    messages = []
    if suggested_action is not None:
        messages.append(
            SimpleNamespace(
                role="assistant",
                content="Offer message",
                created_at=now,
                gemini_raw={
                    "ai_message": "Offer message",
                    "ready_to_classify": True,
                    "classification": {
                        "intent": intent,
                        "confidence": 0.94,
                        "churn_reason_summary": "Test reason",
                        "suggested_action": suggested_action,
                    },
                },
            )
        )
    return SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        stripe_customer_id="cus_testCustomer1234",
        stripe_subscription_id=stripe_subscription_id,
        subscription_tier="pro",
        last_active_date=now.date(),
        monthly_spend_usd=49.0,
        days_inactive=20,
        custom_context={},
        intent=intent,
        confidence=0.94,
        churn_reason_summary="Test reason",
        user_decision=None,
        outcome=None,
        stripe_action_taken=None,
        stripe_error_log=None,
        status=status,
        exchange_count=1,
        created_at=now,
        updated_at=now,
        expires_at=expires_at or (now + timedelta(minutes=15)),
        messages=messages,
    )


class _FakeScalarResult:
    def __init__(self, obj: object | None) -> None:
        self._obj = obj

    def scalar_one_or_none(self) -> object | None:
        return self._obj


class _FakeAsyncSession:
    def __init__(self, session_obj: object | None) -> None:
        self._session_obj = session_obj
        self.added: list[object] = []
        self.commits = 0

    async def execute(self, stmt: object) -> object:
        if "FROM saved_attributions" in str(stmt):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
        return _FakeScalarResult(self._session_obj)

    def add(self, obj: object) -> None:
        self.added.append(obj)

    async def commit(self) -> None:
        self.commits += 1


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Check #1: Subscription ID Resolution
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_resolve_subscription_id_single_and_highest_mrr(monkeypatch: pytest.MonkeyPatch):
    sub_low = _make_subscription("sub_lowMRR111", unit_amount=1900, quantity=1)
    sub_high = _make_subscription("sub_highMRR222", unit_amount=4900, quantity=3)

    list_mock = AsyncMock(
        return_value=SimpleNamespace(data=[sub_low, sub_high])
    )
    monkeypatch.setattr(stripe.Subscription, "list_async", list_mock)

    resolved = await stripe_engine.resolve_subscription_id("cus_testCustomer1234")
    assert resolved == "sub_highMRR222"
    list_mock.assert_awaited_once_with(
        customer="cus_testCustomer1234",
        status="all",
        limit=10,
    )


@pytest.mark.asyncio
async def test_resolve_subscription_id_no_active_raises(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        stripe.Subscription,
        "list_async",
        AsyncMock(return_value=SimpleNamespace(data=[])),
    )
    with pytest.raises(stripe_engine.NoActiveSubscriptionError):
        await stripe_engine.resolve_subscription_id("cus_noSub12345678")


# ---------------------------------------------------------------------------
# Checks #2 & #9: Pause ACCEPT -> pause_collection + COMPLETED
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_resolve_pause_accept_executes_pause_and_completes(
    monkeypatch: pytest.MonkeyPatch,
):
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Acme",
        api_key_hash="hash",
        allowed_origins=["*"],
    )
    session = _make_session(
        tenant_id=tenant.id,
        intent="OFFER_PAUSE",
        suggested_action={"type": "pause", "pause_duration_months": 5},  # > cap 3!
    )
    fake_db = _FakeAsyncSession(session)

    app.dependency_overrides[get_current_tenant] = lambda: tenant
    app.dependency_overrides[get_db] = lambda: fake_db

    list_mock = AsyncMock(
        return_value=SimpleNamespace(data=[_make_subscription("sub_pause123456")])
    )
    modify_mock = AsyncMock(return_value=SimpleNamespace(id="sub_pause123456"))
    monkeypatch.setattr(stripe.Subscription, "list_async", list_mock)
    monkeypatch.setattr(stripe.Subscription, "modify_async", modify_mock)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            f"/api/session/{session.id}/resolve",
            json={"user_decision": "ACCEPT"},
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["outcome"] == "PAUSED"
    assert data["stripe_action_taken"] == "pause_collection"
    assert data["stripe_subscription_id"] == "sub_pause123456"
    assert data["session_status"] == "COMPLETED"

    # Server-side cap: 5 months clamped to 3 months (~90 days from now)
    modify_mock.assert_awaited_once()
    call_args, call_kwargs = modify_mock.call_args
    assert call_args[0] == "sub_pause123456"
    assert call_kwargs["pause_collection"]["behavior"] == "void"
    assert call_kwargs["idempotency_key"] == f"{session.id}:pause"

    resumes_at = call_kwargs["pause_collection"]["resumes_at"]
    expected_ts = int(
        (datetime.now(tz=timezone.utc) + timedelta(days=90)).timestamp()
    )
    assert abs(resumes_at - expected_ts) < 15

    assert session.status == "COMPLETED"
    assert session.outcome == "PAUSED"
    assert session.user_decision == "ACCEPT"
    assert session.stripe_subscription_id == "sub_pause123456"
    assert fake_db.commits == 1


# ---------------------------------------------------------------------------
# Check #3: Pause DECLINE -> cancel_at_period_end
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_resolve_pause_decline_cancels_at_period_end(
    monkeypatch: pytest.MonkeyPatch,
):
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Acme",
        api_key_hash="hash",
        allowed_origins=["*"],
    )
    session = _make_session(
        tenant_id=tenant.id,
        intent="OFFER_PAUSE",
        stripe_subscription_id="sub_existing123",
    )
    fake_db = _FakeAsyncSession(session)

    app.dependency_overrides[get_current_tenant] = lambda: tenant
    app.dependency_overrides[get_db] = lambda: fake_db

    modify_mock = AsyncMock(return_value=SimpleNamespace(id="sub_existing123"))
    monkeypatch.setattr(stripe.Subscription, "modify_async", modify_mock)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            f"/api/session/{session.id}/resolve",
            json={"user_decision": "DECLINE"},
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["outcome"] == "CANCELLED"
    assert data["stripe_action_taken"] == "cancel_at_period_end"
    assert data["session_status"] == "COMPLETED"
    modify_mock.assert_awaited_once_with(
        "sub_existing123",
        cancel_at_period_end=True,
        idempotency_key=f"{session.id}:cancel",
    )


# ---------------------------------------------------------------------------
# Check #4: Discount ACCEPT -> Coupon + v17 discounts=[{"coupon": ...}]
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_resolve_discount_accept_uses_v17_discounts_syntax(
    monkeypatch: pytest.MonkeyPatch,
):
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Acme",
        api_key_hash="hash",
        allowed_origins=["*"],
    )
    session = _make_session(
        tenant_id=tenant.id,
        intent="OFFER_DISCOUNT",
        stripe_subscription_id="sub_disc123",
        suggested_action={
            "type": "discount",
            "discount_percent": 25,
            "discount_duration_months": 3,
        },
    )
    fake_db = _FakeAsyncSession(session)

    app.dependency_overrides[get_current_tenant] = lambda: tenant
    app.dependency_overrides[get_db] = lambda: fake_db

    coupon_mock = AsyncMock(return_value=SimpleNamespace(id="cpn_test25off"))
    modify_mock = AsyncMock(return_value=SimpleNamespace(id="sub_disc123"))
    monkeypatch.setattr(stripe.Coupon, "create_async", coupon_mock)
    monkeypatch.setattr(stripe.Subscription, "modify_async", modify_mock)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            f"/api/session/{session.id}/resolve",
            json={"user_decision": "ACCEPT"},
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["outcome"] == "DISCOUNTED"
    assert data["stripe_action_taken"] == "apply_coupon"
    assert data["session_status"] == "COMPLETED"

    coupon_mock.assert_awaited_once_with(
        percent_off=25,
        duration="repeating",
        duration_in_months=3,
        name="Churn-Rescue 25% off for 3mo",
        idempotency_key=f"{session.id}:coupon",
    )
    modify_mock.assert_awaited_once_with(
        "sub_disc123",
        discounts=[{"coupon": "cpn_test25off"}],
        idempotency_key=f"{session.id}:discount",
    )


# ---------------------------------------------------------------------------
# Checks #5 & #6: Discount DECLINE & PROCESS_CANCEL -> cancel_at_period_end
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("intent", "decision"),
    [
        ("OFFER_DISCOUNT", "DECLINE"),
        ("PROCESS_CANCEL", "ACCEPT"),
        ("PROCESS_CANCEL", "DECLINE"),
    ],
)
async def test_resolve_decline_or_process_cancel_cancels_at_period_end(
    monkeypatch: pytest.MonkeyPatch,
    intent: str,
    decision: str,
):
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Acme",
        api_key_hash="hash",
        allowed_origins=["*"],
    )
    session = _make_session(
        tenant_id=tenant.id,
        intent=intent,
        stripe_subscription_id="sub_cancel999",
    )
    fake_db = _FakeAsyncSession(session)

    app.dependency_overrides[get_current_tenant] = lambda: tenant
    app.dependency_overrides[get_db] = lambda: fake_db

    modify_mock = AsyncMock(return_value=SimpleNamespace(id="sub_cancel999"))
    monkeypatch.setattr(stripe.Subscription, "modify_async", modify_mock)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            f"/api/session/{session.id}/resolve",
            json={"user_decision": decision},
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["outcome"] == "CANCELLED"
    assert data["stripe_action_taken"] == "cancel_at_period_end"
    assert data["session_status"] == "COMPLETED"
    modify_mock.assert_awaited_once_with(
        "sub_cancel999",
        cancel_at_period_end=True,
        idempotency_key=f"{session.id}:cancel",
    )


# ---------------------------------------------------------------------------
# Check #7: Retry once with 2s async delay on Stripe 5xx / 429
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_retry_once_on_5xx_then_succeed(monkeypatch: pytest.MonkeyPatch):
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Acme",
        api_key_hash="hash",
        allowed_origins=["*"],
    )
    session = _make_session(
        tenant_id=tenant.id,
        intent="OFFER_PAUSE",
        stripe_subscription_id="sub_retry123",
    )
    fake_db = _FakeAsyncSession(session)

    app.dependency_overrides[get_current_tenant] = lambda: tenant
    app.dependency_overrides[get_db] = lambda: fake_db

    err_500 = stripe.APIError("Stripe 500 internal error", http_status=500)
    modify_mock = AsyncMock(
        side_effect=[err_500, SimpleNamespace(id="sub_retry123")]
    )
    sleep_mock = AsyncMock()
    monkeypatch.setattr(stripe.Subscription, "modify_async", modify_mock)

    with patch("app.services.stripe_engine.asyncio.sleep", sleep_mock):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{session.id}/resolve",
                json={"user_decision": "ACCEPT"},
            )

    assert resp.status_code == 200
    assert resp.json()["outcome"] == "PAUSED"
    assert resp.json()["session_status"] == "COMPLETED"
    assert modify_mock.await_count == 2
    sleep_mock.assert_awaited_once_with(2.0)


# ---------------------------------------------------------------------------
# Checks #7, #8 & #10: Retry exhausted -> Mandatory Fallback Cancel + STRIPE_ERROR
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_pause_failure_after_retry_executes_mandatory_fallback_cancel(
    monkeypatch: pytest.MonkeyPatch,
):
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Acme",
        api_key_hash="hash",
        allowed_origins=["*"],
    )
    session = _make_session(
        tenant_id=tenant.id,
        intent="OFFER_PAUSE",
        stripe_subscription_id="sub_fallback123",
    )
    fake_db = _FakeAsyncSession(session)

    app.dependency_overrides[get_current_tenant] = lambda: tenant
    app.dependency_overrides[get_db] = lambda: fake_db

    err_503 = stripe.APIError("Service unavailable", http_status=503)
    # 1st pause attempt (503), 2nd pause retry (503), 3rd fallback cancel (succeeds!)
    modify_mock = AsyncMock(
        side_effect=[err_503, err_503, SimpleNamespace(id="sub_fallback123")]
    )
    sleep_mock = AsyncMock()
    monkeypatch.setattr(stripe.Subscription, "modify_async", modify_mock)

    with patch("app.services.stripe_engine.asyncio.sleep", sleep_mock):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{session.id}/resolve",
                json={"user_decision": "ACCEPT"},
            )

    assert resp.status_code == 200
    data = resp.json()
    assert data["outcome"] == "CANCELLED"
    assert data["stripe_action_taken"] == "fallback_cancel_at_period_end"
    assert data["session_status"] == "STRIPE_ERROR"
    assert "cancelled" in data["confirmation_message"].lower()

    # Verify 2 pause attempts + 1 fallback cancel attempt
    assert modify_mock.await_count == 3
    fallback_call = modify_mock.call_args_list[2]
    assert fallback_call.kwargs["cancel_at_period_end"] is True
    assert fallback_call.kwargs["idempotency_key"] == f"{session.id}:fallback_cancel"

    sleep_mock.assert_awaited_once_with(2.0)
    assert session.status == "STRIPE_ERROR"
    assert session.outcome == "STRIPE_ERROR"
    assert session.stripe_error_log is not None
    assert session.stripe_error_log["action"] == "pause_collection"
    assert session.stripe_error_log["http_status"] == 503
    assert session.stripe_error_log["fallback_cancel_succeeded"] is True


@pytest.mark.asyncio
async def test_discount_4xx_failure_executes_fallback_cancel_without_retry(
    monkeypatch: pytest.MonkeyPatch,
):
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Acme",
        api_key_hash="hash",
        allowed_origins=["*"],
    )
    session = _make_session(
        tenant_id=tenant.id,
        intent="OFFER_DISCOUNT",
        stripe_subscription_id="sub_discFail123",
    )
    fake_db = _FakeAsyncSession(session)

    app.dependency_overrides[get_current_tenant] = lambda: tenant
    app.dependency_overrides[get_db] = lambda: fake_db

    err_400 = stripe.InvalidRequestError("Coupon invalid", param="percent_off", http_status=400)
    coupon_mock = AsyncMock(side_effect=err_400)
    modify_mock = AsyncMock(return_value=SimpleNamespace(id="sub_discFail123"))
    sleep_mock = AsyncMock()

    monkeypatch.setattr(stripe.Coupon, "create_async", coupon_mock)
    monkeypatch.setattr(stripe.Subscription, "modify_async", modify_mock)

    with patch("app.services.stripe_engine.asyncio.sleep", sleep_mock):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{session.id}/resolve",
                json={"user_decision": "ACCEPT"},
            )

    assert resp.status_code == 200
    data = resp.json()
    assert data["outcome"] == "CANCELLED"
    assert data["stripe_action_taken"] == "fallback_cancel_at_period_end"
    assert data["session_status"] == "STRIPE_ERROR"
    # 4xx must NOT retry
    assert coupon_mock.await_count == 1
    sleep_mock.assert_not_awaited()
    modify_mock.assert_awaited_once_with(
        "sub_discFail123",
        cancel_at_period_end=True,
        idempotency_key=f"{session.id}:fallback_cancel",
    )


@pytest.mark.asyncio
async def test_process_cancel_failure_does_not_recancel_and_logs_stripe_error(
    monkeypatch: pytest.MonkeyPatch,
):
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Acme",
        api_key_hash="hash",
        allowed_origins=["*"],
    )
    session = _make_session(
        tenant_id=tenant.id,
        intent="PROCESS_CANCEL",
        stripe_subscription_id="sub_cancelFail123",
    )
    fake_db = _FakeAsyncSession(session)

    app.dependency_overrides[get_current_tenant] = lambda: tenant
    app.dependency_overrides[get_db] = lambda: fake_db

    err_500 = stripe.APIError("Cancel failed", http_status=500)
    modify_mock = AsyncMock(side_effect=[err_500, err_500])
    sleep_mock = AsyncMock()
    monkeypatch.setattr(stripe.Subscription, "modify_async", modify_mock)

    with patch("app.services.stripe_engine.asyncio.sleep", sleep_mock):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{session.id}/resolve",
                json={"user_decision": "ACCEPT"},
            )

    assert resp.status_code == 502
    # 2 attempts (initial + 1 retry), NO fallback re-cancel
    assert modify_mock.await_count == 2
    sleep_mock.assert_awaited_once_with(2.0)
    assert session.status == "STRIPE_ERROR"
    assert session.outcome == "STRIPE_ERROR"
    assert session.stripe_error_log is not None
    assert session.stripe_error_log["action"] == "cancel_at_period_end"


# ---------------------------------------------------------------------------
# Guardrails: Non-ACTIVE, expired, and unclassified sessions rejected (4xx)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_resolve_rejects_unclassified_expired_and_completed_sessions():
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Acme",
        api_key_hash="hash",
        allowed_origins=["*"],
    )
    app.dependency_overrides[get_current_tenant] = lambda: tenant

    # 1. Unclassified session -> 400
    unclassified = _make_session(tenant_id=tenant.id, status="ACTIVE", intent=None)
    app.dependency_overrides[get_db] = lambda: _FakeAsyncSession(unclassified)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r1 = await client.post(
            f"/api/session/{unclassified.id}/resolve",
            json={"user_decision": "ACCEPT"},
        )
    assert r1.status_code == 400

    # 2. Expired session -> 410 and status updated to EXPIRED
    expired = _make_session(
        tenant_id=tenant.id,
        status="PENDING_USER_DECISION",
        intent="OFFER_PAUSE",
        expires_at=datetime.now(tz=timezone.utc) - timedelta(minutes=1),
    )
    app.dependency_overrides[get_db] = lambda: _FakeAsyncSession(expired)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r2 = await client.post(
            f"/api/session/{expired.id}/resolve",
            json={"user_decision": "ACCEPT"},
        )
    assert r2.status_code == 410
    assert expired.status == "EXPIRED"

    # 3. Already COMPLETED session -> 409
    completed = _make_session(
        tenant_id=tenant.id, status="COMPLETED", intent="OFFER_PAUSE"
    )
    app.dependency_overrides[get_db] = lambda: _FakeAsyncSession(completed)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r3 = await client.post(
            f"/api/session/{completed.id}/resolve",
            json={"user_decision": "ACCEPT"},
        )
    assert r3.status_code == 409


@pytest.mark.asyncio
async def test_resolve_returns_404_when_no_active_subscription(
    monkeypatch: pytest.MonkeyPatch,
):
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Acme",
        api_key_hash="hash",
        allowed_origins=["*"],
    )
    session = _make_session(
        tenant_id=tenant.id,
        intent="OFFER_PAUSE",
        stripe_subscription_id=None,
    )
    app.dependency_overrides[get_current_tenant] = lambda: tenant
    app.dependency_overrides[get_db] = lambda: _FakeAsyncSession(session)

    monkeypatch.setattr(
        stripe.Subscription,
        "list_async",
        AsyncMock(return_value=SimpleNamespace(data=[])),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            f"/api/session/{session.id}/resolve",
            json={"user_decision": "ACCEPT"},
        )

    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_discount_bounds_clamped_and_rate_limit_retries(
    monkeypatch: pytest.MonkeyPatch,
):
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Acme",
        api_key_hash="hash",
        allowed_origins=["*"],
    )
    session = _make_session(
        tenant_id=tenant.id,
        intent="OFFER_DISCOUNT",
        stripe_subscription_id="sub_clamp123",
        suggested_action={
            "type": "discount",
            "discount_percent": 50,         # > 30% cap
            "discount_duration_months": 6,  # > 3mo cap
        },
    )
    fake_db = _FakeAsyncSession(session)

    app.dependency_overrides[get_current_tenant] = lambda: tenant
    app.dependency_overrides[get_db] = lambda: fake_db

    err_429 = stripe.RateLimitError("Too many requests", http_status=429)
    coupon_mock = AsyncMock(
        side_effect=[err_429, SimpleNamespace(id="cpn_clamped30")]
    )
    modify_mock = AsyncMock(return_value=SimpleNamespace(id="sub_clamp123"))
    sleep_mock = AsyncMock()

    monkeypatch.setattr(stripe.Coupon, "create_async", coupon_mock)
    monkeypatch.setattr(stripe.Subscription, "modify_async", modify_mock)

    with patch("app.services.stripe_engine.asyncio.sleep", sleep_mock):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{session.id}/resolve",
                json={"user_decision": "ACCEPT"},
            )

    assert resp.status_code == 200
    assert resp.json()["outcome"] == "DISCOUNTED"
    sleep_mock.assert_awaited_once_with(2.0)
    assert coupon_mock.await_count == 2
    coupon_mock.assert_awaited_with(
        percent_off=30,
        duration="repeating",
        duration_in_months=3,
        name="Churn-Rescue 30% off for 3mo",
        idempotency_key=f"{session.id}:coupon",
    )
