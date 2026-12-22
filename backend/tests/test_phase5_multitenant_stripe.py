"""Phase 5 Step 5.4 tests — Multi-tenant Stripe execution & Connect/Billing webhooks."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import uuid

import httpx
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql.elements import BinaryExpression, BooleanClauseList

from app.config import settings
from app.database import get_db
from app.main import app
from app.models.commission import CommissionLedger, SavedAttribution
from app.models.session import ChurnSession, SessionMessage
from app.models.tenant import Tenant
from app.schemas.intent import ChurnIntent
from app.services import stripe_engine
from app.utils.security import hash_api_key

TEST_RAW_KEY = "cr_live_phase5_multitenant_key"
TEST_PLATFORM_WEBHOOK_SECRET = "whsec_platform_phase54_12345"
TEST_CONNECT_WEBHOOK_SECRET = "whsec_connect_phase54_67890"


def _sign_stripe_payload(payload_bytes: bytes, secret: str) -> str:
    timestamp = int(time.time())
    signed_payload = f"{timestamp}.{payload_bytes.decode('utf-8')}".encode("utf-8")
    signature = hmac.new(
        secret.encode("utf-8"), signed_payload, hashlib.sha256
    ).hexdigest()
    return f"t={timestamp},v1={signature}"


def _make_tenant(
    *,
    raw_key: str = TEST_RAW_KEY,
    stripe_account_id: str | None = "acct_tenant_a",
    stripe_connect_status: str = "CONNECTED",
    billing_customer_id: str | None = None,
    billing_subscription_id: str | None = None,
    billing_status: str = "INACTIVE",
) -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        company_name="Phase 5.4 Co",
        api_key_hash=hash_api_key(raw_key),
        api_key_prefix=raw_key[:12],
        allowed_origins=["http://localhost:3000"],
        stripe_connect=stripe_account_id is not None,
        stripe_account_id=stripe_account_id,
        stripe_connect_status=stripe_connect_status,
        billing_customer_id=billing_customer_id,
        billing_subscription_id=billing_subscription_id,
        billing_status=billing_status,
        lite_price_id="price_1LitePhase54",
        lite_plan_name="Lite Plan",
        lite_plan_price_usd=Decimal("29.00"),
        onboarding_url="https://cal.com/phase54/onboarding",
        max_trial_extension_days=21,
        offer_policy={},
    )


def _make_subscription(
    *,
    sub_id: str = "sub_mt_001",
    status: str = "active",
    price_id: str = "price_pro_149",
    trial_end: int | None = None,
) -> dict[str, object]:
    return {
        "id": sub_id,
        "status": status,
        "trial_end": trial_end,
        "items": {
            "data": [
                {
                    "id": "si_mt_1",
                    "quantity": 1,
                    "price": {
                        "id": price_id,
                        "unit_amount": 14900,
                    },
                }
            ]
        },
    }


def _make_session(
    *,
    tenant_id: uuid.UUID,
    intent: str = "OFFER_PAUSE",
    suggested_action: dict | None = None,
    stripe_customer_id: str = "cus_mt_01",
) -> ChurnSession:
    session_id = uuid.uuid4()
    now = datetime.now(tz=timezone.utc)
    action = suggested_action or {"type": "pause", "pause_duration_months": 2}
    msg = SessionMessage(
        id=uuid.uuid4(),
        session_id=session_id,
        role="assistant",
        content="Offer presented.",
        gemini_raw={
            "ai_message": "Offer presented.",
            "ready_to_classify": True,
            "classification": {
                "intent": intent,
                "confidence": 0.94,
                "churn_reason_summary": "Seasonal pause",
                "suggested_action": action,
            },
        },
        created_at=now,
    )
    return ChurnSession(
        id=session_id,
        tenant_id=tenant_id,
        stripe_customer_id=stripe_customer_id,
        stripe_subscription_id=None,
        subscription_tier="team",
        subscription_status="active",
        last_active_date=now.date(),
        monthly_spend_usd=149.0,
        days_inactive=20,
        custom_context={},
        intent=intent,
        status="PENDING_USER_DECISION",
        exchange_count=1,
        expires_at=now + timedelta(minutes=15),
        messages=[msg],
    )


def _eval_where(obj: object, expr: object) -> bool:
    if expr is None:
        return True
    if isinstance(expr, BooleanClauseList):
        op_name = getattr(expr.operator, "__name__", "")
        results = [_eval_where(obj, clause) for clause in expr.clauses]
        return any(results) if op_name == "or_" else all(results)
    if isinstance(expr, BinaryExpression):
        left_key = getattr(expr.left, "key", None)
        if left_key is None or not hasattr(obj, left_key):
            return True
        left_val = getattr(obj, left_key)
        if hasattr(expr.right, "value"):
            right_val = expr.right.value
        else:
            right_key = getattr(expr.right, "key", None)
            if right_key is not None and hasattr(obj, right_key):
                right_val = getattr(obj, right_key)
            else:
                return True
        op_name = getattr(expr.operator, "__name__", "")
        if op_name == "eq":
            return left_val == right_val
        if op_name == "ne":
            return left_val != right_val
        if op_name == "lt":
            return left_val < right_val
    return True


class _MultiTenantFakeDb:
    """In-memory AsyncSession covering Tenant, ChurnSession, SavedAttribution, CommissionLedger."""

    def __init__(
        self,
        *,
        tenants: list[Tenant] | None = None,
        sessions: list[ChurnSession] | None = None,
        attributions: list[SavedAttribution] | None = None,
        ledger: list[CommissionLedger] | None = None,
    ) -> None:
        self.tenants = list(tenants or [])
        self.sessions = list(sessions or [])
        self.attributions = list(attributions or [])
        self.ledger = list(ledger or [])
        self.pending: list[object] = []

    def _result(self, items: list[object]) -> SimpleNamespace:
        return SimpleNamespace(
            scalar_one_or_none=lambda: items[0] if items else None,
            scalars=lambda: SimpleNamespace(
                all=lambda: list(items),
                first=lambda: items[0] if items else None,
            ),
        )

    async def execute(self, stmt: object) -> SimpleNamespace:
        sql = str(stmt)
        where = getattr(stmt, "whereclause", None)

        if "FROM tenants" in sql:
            return self._result([t for t in self.tenants if _eval_where(t, where)])
        if "FROM churn_sessions" in sql:
            return self._result([s for s in self.sessions if _eval_where(s, where)])
        if "FROM saved_attributions" in sql:
            pool = self.attributions + [
                o for o in self.pending if isinstance(o, SavedAttribution)
            ]
            matched = [a for a in pool if _eval_where(a, where)]
            matched.sort(key=lambda a: a.created_at, reverse=True)
            return self._result(matched)
        if "FROM commission_ledger" in sql:
            pool = self.ledger + [
                o for o in self.pending if isinstance(o, CommissionLedger)
            ]
            matched = [entry for entry in pool if _eval_where(entry, where)]
            return self._result(matched)

        return self._result([])

    def add(self, obj: object) -> None:
        if getattr(obj, "id", None) is None:
            setattr(obj, "id", uuid.uuid4())
        if getattr(obj, "created_at", None) is None:
            setattr(obj, "created_at", datetime.now(tz=timezone.utc))
        self.pending.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        for obj in self.pending:
            if isinstance(obj, ChurnSession) and obj not in self.sessions:
                self.sessions.append(obj)
            elif isinstance(obj, SavedAttribution):
                if any(a.churn_session_id == obj.churn_session_id for a in self.attributions):
                    raise IntegrityError("unique churn_session_id", None, Exception("dup"))
                self.attributions.append(obj)
            elif isinstance(obj, CommissionLedger):
                if any(
                    entry.stripe_event_id == obj.stripe_event_id
                    or entry.stripe_invoice_id == obj.stripe_invoice_id
                    for entry in self.ledger
                ):
                    raise IntegrityError("unique ledger key", None, Exception("dup"))
                self.ledger.append(obj)
        self.pending.clear()

    async def rollback(self) -> None:
        self.pending.clear()

    async def refresh(self, _obj: object) -> None:
        return None


@pytest.fixture(autouse=True)
def _cleanup(monkeypatch: pytest.MonkeyPatch):
    app.dependency_overrides.clear()
    if hasattr(app.state, "limiter"):
        app.state.limiter.reset()
    monkeypatch.setattr(settings, "STRIPE_WEBHOOK_SECRET", TEST_PLATFORM_WEBHOOK_SECRET)
    monkeypatch.setattr(
        settings, "STRIPE_CONNECT_WEBHOOK_SECRET", TEST_CONNECT_WEBHOOK_SECRET
    )
    yield
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 1. stripe_engine forwards stripe_account when set and omits when None
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_stripe_engine_forwards_stripe_account_and_omits_when_none():
    sub_active = _make_subscription(sub_id="sub_conn_1", status="active")
    sub_trial = _make_subscription(
        sub_id="sub_conn_trial",
        status="trialing",
        trial_end=int((datetime.now(tz=timezone.utc) + timedelta(days=5)).timestamp()),
    )

    with (
        patch(
            "app.services.stripe_engine.stripe.Subscription.list_async",
            AsyncMock(return_value=SimpleNamespace(data=[sub_active])),
        ) as mock_list,
        patch(
            "app.services.stripe_engine.stripe.Subscription.retrieve_async",
            AsyncMock(side_effect=[sub_active, sub_trial, sub_active, sub_trial]),
        ) as mock_retrieve,
        patch(
            "app.services.stripe_engine.stripe.Coupon.create_async",
            AsyncMock(return_value=SimpleNamespace(id="cpn_mt_1")),
        ) as mock_coupon,
        patch(
            "app.services.stripe_engine.stripe.Subscription.modify_async",
            AsyncMock(return_value=SimpleNamespace(id="sub_conn_1")),
        ) as mock_modify,
    ):
        # Connected tenant (acct_tenant_a) across all helpers
        resolved_id = await stripe_engine.resolve_subscription_id(
            "cus_mt_1", stripe_account="acct_tenant_a"
        )
        assert resolved_id == "sub_conn_1"
        assert mock_list.call_args.kwargs["stripe_account"] == "acct_tenant_a"

        await stripe_engine.execute_pause(
            "sub_conn_1", 2, idempotency_key="p1", stripe_account="acct_tenant_a"
        )
        assert mock_modify.call_args.kwargs["stripe_account"] == "acct_tenant_a"

        await stripe_engine.execute_discount(
            "sub_conn_1",
            20,
            2,
            session_id="s1",
            stripe_account="acct_tenant_a",
        )
        assert mock_coupon.call_args.kwargs["stripe_account"] == "acct_tenant_a"
        assert mock_modify.call_args.kwargs["stripe_account"] == "acct_tenant_a"

        await stripe_engine.apply_downsell(
            "sub_conn_1",
            "price_1LitePhase54",
            idempotency_key="d1",
            stripe_account="acct_tenant_a",
        )
        assert mock_retrieve.call_args.kwargs["stripe_account"] == "acct_tenant_a"
        assert mock_modify.call_args.kwargs["stripe_account"] == "acct_tenant_a"

        await stripe_engine.apply_trial_extension(
            "sub_conn_trial",
            10,
            max_days=21,
            idempotency_key="t1",
            stripe_account="acct_tenant_a",
        )
        assert mock_retrieve.call_args.kwargs["stripe_account"] == "acct_tenant_a"
        assert mock_modify.call_args.kwargs["stripe_account"] == "acct_tenant_a"

        await stripe_engine.execute_cancel(
            "sub_conn_1", idempotency_key="c1", stripe_account="acct_tenant_a"
        )
        assert mock_modify.call_args.kwargs["stripe_account"] == "acct_tenant_a"

        # Unconnected tenant (stripe_account=None) MUST omit the stripe_account kwarg
        mock_list.reset_mock()
        mock_retrieve.reset_mock()
        mock_coupon.reset_mock()
        mock_modify.reset_mock()

        await stripe_engine.resolve_subscription_id("cus_mt_1", stripe_account=None)
        assert "stripe_account" not in mock_list.call_args.kwargs

        await stripe_engine.execute_pause("sub_conn_1", 2, stripe_account=None)
        assert "stripe_account" not in mock_modify.call_args.kwargs

        await stripe_engine.execute_discount("sub_conn_1", 20, 2, stripe_account=None)
        assert "stripe_account" not in mock_coupon.call_args.kwargs
        assert "stripe_account" not in mock_modify.call_args.kwargs

        await stripe_engine.apply_downsell(
            "sub_conn_1", "price_1LitePhase54", stripe_account=None
        )
        assert "stripe_account" not in mock_retrieve.call_args.kwargs
        assert "stripe_account" not in mock_modify.call_args.kwargs

        await stripe_engine.apply_trial_extension(
            "sub_conn_trial", 10, stripe_account=None
        )
        assert "stripe_account" not in mock_retrieve.call_args.kwargs
        assert "stripe_account" not in mock_modify.call_args.kwargs

        await stripe_engine.execute_cancel("sub_conn_1", stripe_account=None)
        assert "stripe_account" not in mock_modify.call_args.kwargs


# ---------------------------------------------------------------------------
# 2. /api/session/{id}/resolve passes tenant.stripe_account_id to stripe_engine
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_session_resolve_forwards_tenant_stripe_account_id():
    tenant = _make_tenant(stripe_account_id="acct_connected_xyz")
    session = _make_session(tenant_id=tenant.id, intent="OFFER_PAUSE")
    fake_db = _MultiTenantFakeDb(tenants=[tenant], sessions=[session])
    app.dependency_overrides[get_db] = lambda: fake_db

    sub = _make_subscription(sub_id="sub_ConnResolve01", status="active")

    with (
        patch(
            "app.services.stripe_engine.stripe.Subscription.list_async",
            AsyncMock(return_value=SimpleNamespace(data=[sub])),
        ) as mock_list,
        patch(
            "app.services.stripe_engine.stripe.Subscription.modify_async",
            AsyncMock(return_value=SimpleNamespace(id="sub_ConnResolve01")),
        ) as mock_modify,
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{session.id}/resolve",
                headers={"X-Api-Key": TEST_RAW_KEY, "Origin": "http://localhost:3000"},
                json={"user_decision": "ACCEPT"},
            )

        assert resp.status_code == 200
        assert resp.json()["outcome"] == "PAUSED"
        assert mock_list.call_args.kwargs["stripe_account"] == "acct_connected_xyz"
        assert mock_modify.call_args.kwargs["stripe_account"] == "acct_connected_xyz"
        assert len(fake_db.attributions) == 1
        assert fake_db.attributions[0].tenant_id == tenant.id


# ---------------------------------------------------------------------------
# 3. Connect webhook signature verified with STRIPE_CONNECT_WEBHOOK_SECRET
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_connect_webhook_signature_uses_connect_secret(
    monkeypatch: pytest.MonkeyPatch,
):
    fake_db = _MultiTenantFakeDb(tenants=[])
    app.dependency_overrides[get_db] = lambda: fake_db

    event = {
        "id": "evt_connect_sig_1",
        "type": "invoice.payment_succeeded",
        "account": "acct_unknown_999",
        "data": {"object": {"id": "in_1", "amount_paid": 1000}},
    }
    raw = json.dumps(event).encode("utf-8")
    sig_connect = _sign_stripe_payload(raw, TEST_CONNECT_WEBHOOK_SECRET)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_ok = await client.post(
            "/api/webhook/stripe",
            content=raw,
            headers={"Stripe-Signature": sig_connect},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["action_taken"] == "ignored"

        # Wrong signature fails with 400
        r_bad = await client.post(
            "/api/webhook/stripe",
            content=raw,
            headers={"Stripe-Signature": "t=123,v1=bad"},
        )
        assert r_bad.status_code == 400

        # Neither secret configured -> 503
        monkeypatch.setattr(settings, "STRIPE_WEBHOOK_SECRET", "")
        monkeypatch.setattr(settings, "STRIPE_CONNECT_WEBHOOK_SECRET", "")
        r_503 = await client.post(
            "/api/webhook/stripe",
            content=raw,
            headers={"Stripe-Signature": sig_connect},
        )
        assert r_503.status_code == 503


# ---------------------------------------------------------------------------
# 4. Connect invoice.payment_succeeded strictly isolated to event.account tenant
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_connect_invoice_webhook_isolated_to_event_account_tenant():
    tenant_a = _make_tenant(raw_key="cr_live_key_a", stripe_account_id="acct_tenant_a")
    tenant_b = _make_tenant(raw_key="cr_live_key_b", stripe_account_id="acct_tenant_b")

    # Even if both have identical stripe_subscription_id in tests, acct_tenant_a MUST only touch tenant_a
    now = datetime.now(tz=timezone.utc)
    attr_b = SavedAttribution(
        id=uuid.uuid4(),
        tenant_id=tenant_b.id,
        churn_session_id=uuid.uuid4(),
        stripe_customer_id="cus_shared",
        stripe_subscription_id="sub_shared_123",
        saved_outcome="PAUSED",
        commission_rate_bps=1000,
        cycles_total=3,
        cycles_billed=0,
        status="ACTIVE",
        created_at=now,
        updated_at=now,
    )
    fake_db = _MultiTenantFakeDb(
        tenants=[tenant_a, tenant_b],
        attributions=[attr_b],
    )
    app.dependency_overrides[get_db] = lambda: fake_db

    async def _send_connect(event: dict) -> httpx.Response:
        raw = json.dumps(event).encode("utf-8")
        sig = _sign_stripe_payload(raw, TEST_CONNECT_WEBHOOK_SECRET)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.post(
                "/api/webhook/stripe",
                content=raw,
                headers={"Stripe-Signature": sig},
            )

    # Event from acct_tenant_a must NOT touch attr_b (belongs to tenant_b)
    r_cross = await _send_connect(
        {
            "id": "evt_conn_cross_1",
            "type": "invoice.payment_succeeded",
            "account": "acct_tenant_a",
            "data": {
                "object": {
                    "id": "in_conn_cross_1",
                    "amount_paid": 5000,
                    "currency": "usd",
                    "subscription": "sub_shared_123",
                }
            },
        }
    )
    assert r_cross.status_code == 200
    assert r_cross.json()["action_taken"] == "ignored"
    assert attr_b.cycles_billed == 0
    assert len(fake_db.ledger) == 0

    # Now add Tenant A's attribution -> acct_tenant_a records commission for Tenant A only
    attr_a = SavedAttribution(
        id=uuid.uuid4(),
        tenant_id=tenant_a.id,
        churn_session_id=uuid.uuid4(),
        stripe_customer_id="cus_a",
        stripe_subscription_id="sub_shared_123",
        saved_outcome="DISCOUNTED",
        commission_rate_bps=1000,
        cycles_total=3,
        cycles_billed=0,
        status="ACTIVE",
        created_at=now + timedelta(seconds=1),
        updated_at=now + timedelta(seconds=1),
    )
    fake_db.attributions.append(attr_a)

    r_ok = await _send_connect(
        {
            "id": "evt_conn_ok_1",
            "type": "invoice.payment_succeeded",
            "account": "acct_tenant_a",
            "data": {
                "object": {
                    "id": "in_conn_ok_1",
                    "amount_paid": 14900,
                    "currency": "usd",
                    "subscription": "sub_shared_123",
                }
            },
        }
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["action_taken"] == "recorded"
    assert r_ok.json()["commission_due_cents"] == 1490
    assert attr_a.cycles_billed == 1
    assert attr_b.cycles_billed == 0
    assert len(fake_db.ledger) == 1
    assert fake_db.ledger[0].tenant_id == tenant_a.id


# ---------------------------------------------------------------------------
# 5. Connect account.application.deauthorized disconnects tenant cleanly
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_connect_deauthorized_webhook_clears_account_and_sets_disconnected():
    tenant = _make_tenant(
        stripe_account_id="acct_deauth_1",
        stripe_connect_status="CONNECTED",
    )
    fake_db = _MultiTenantFakeDb(tenants=[tenant])
    app.dependency_overrides[get_db] = lambda: fake_db

    event = {
        "id": "evt_deauth_1",
        "type": "account.application.deauthorized",
        "account": "acct_deauth_1",
        "data": {"object": {"id": "ca_app_1"}},
    }
    raw = json.dumps(event).encode("utf-8")
    sig = _sign_stripe_payload(raw, TEST_CONNECT_WEBHOOK_SECRET)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/webhook/stripe",
            content=raw,
            headers={"Stripe-Signature": sig},
        )

    assert resp.status_code == 200
    assert resp.json()["action_taken"] == "connect_disconnected"
    assert tenant.stripe_account_id is None
    assert tenant.stripe_connect_status == "DISCONNECTED"


# ---------------------------------------------------------------------------
# 6. Platform checkout.session.completed activates billing on Tenant
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_platform_checkout_completed_activates_tenant_billing():
    tenant = _make_tenant(billing_status="INACTIVE")
    fake_db = _MultiTenantFakeDb(tenants=[tenant])
    app.dependency_overrides[get_db] = lambda: fake_db

    event = {
        "id": "evt_checkout_1",
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "id": "cs_test_1",
                "customer": "cus_platform_01",
                "subscription": "sub_platform_01",
                "metadata": {"tenant_id": str(tenant.id)},
            }
        },
    }
    raw = json.dumps(event).encode("utf-8")
    sig = _sign_stripe_payload(raw, TEST_PLATFORM_WEBHOOK_SECRET)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/webhook/stripe",
            content=raw,
            headers={"Stripe-Signature": sig},
        )

    assert resp.status_code == 200
    assert resp.json()["action_taken"] == "billing_updated"
    assert tenant.billing_customer_id == "cus_platform_01"
    assert tenant.billing_subscription_id == "sub_platform_01"
    assert tenant.billing_status == "ACTIVE"

    # Re-delivering checkout.session.completed after /sync is cleanly idempotent
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp_dup = await client.post(
            "/api/webhook/stripe",
            content=raw,
            headers={"Stripe-Signature": sig},
        )
    assert resp_dup.status_code == 200
    assert resp_dup.json()["action_taken"] == "billing_updated"
    assert tenant.billing_status == "ACTIVE"

    # Unpaid delayed checkout.session.completed must not prematurely activate billing
    tenant_unpaid = _make_tenant(billing_status="INACTIVE")
    fake_db.tenants.append(tenant_unpaid)
    unpaid_event = {
        "id": "evt_checkout_unpaid",
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "id": "cs_test_unpaid",
                "mode": "subscription",
                "status": "complete",
                "payment_status": "unpaid",
                "customer": "cus_platform_unpaid",
                "subscription": "sub_platform_unpaid",
                "metadata": {"tenant_id": str(tenant_unpaid.id)},
            }
        },
    }
    raw_unpaid = json.dumps(unpaid_event).encode("utf-8")
    sig_unpaid = _sign_stripe_payload(raw_unpaid, TEST_PLATFORM_WEBHOOK_SECRET)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp_unpaid = await client.post(
            "/api/webhook/stripe",
            content=raw_unpaid,
            headers={"Stripe-Signature": sig_unpaid},
        )
    assert resp_unpaid.status_code == 200
    assert resp_unpaid.json()["action_taken"] == "ignored"
    assert tenant_unpaid.billing_status == "INACTIVE"


# ---------------------------------------------------------------------------
# 7. Platform customer.subscription.updated transitions PAST_DUE <-> ACTIVE
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_platform_subscription_updated_transitions_past_due_and_active():
    tenant = _make_tenant(
        billing_customer_id="cus_plat_upd",
        billing_subscription_id="sub_plat_upd",
        billing_status="ACTIVE",
    )
    fake_db = _MultiTenantFakeDb(tenants=[tenant])
    app.dependency_overrides[get_db] = lambda: fake_db

    async def _send_platform(event: dict) -> httpx.Response:
        raw = json.dumps(event).encode("utf-8")
        sig = _sign_stripe_payload(raw, TEST_PLATFORM_WEBHOOK_SECRET)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.post(
                "/api/webhook/stripe",
                content=raw,
                headers={"Stripe-Signature": sig},
            )

    r_past_due = await _send_platform(
        {
            "id": "evt_sub_past_due",
            "type": "customer.subscription.updated",
            "data": {
                "object": {
                    "id": "sub_plat_upd",
                    "customer": "cus_plat_upd",
                    "status": "past_due",
                }
            },
        }
    )
    assert r_past_due.status_code == 200
    assert r_past_due.json()["action_taken"] == "billing_updated"
    assert tenant.billing_status == "PAST_DUE"

    r_active = await _send_platform(
        {
            "id": "evt_sub_active",
            "type": "customer.subscription.updated",
            "data": {
                "object": {
                    "id": "sub_plat_upd",
                    "customer": "cus_plat_upd",
                    "status": "active",
                }
            },
        }
    )
    assert r_active.status_code == 200
    assert r_active.json()["action_taken"] == "billing_updated"
    assert tenant.billing_status == "ACTIVE"


# ---------------------------------------------------------------------------
# 8. Platform customer.subscription.deleted cancels billing without touching attributions
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_platform_subscription_deleted_cancels_billing_and_preserves_attributions():
    tenant = _make_tenant(
        billing_customer_id="cus_plat_del",
        billing_subscription_id="sub_plat_del",
        billing_status="ACTIVE",
    )
    now = datetime.now(tz=timezone.utc)
    unrelated_attr = SavedAttribution(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        churn_session_id=uuid.uuid4(),
        stripe_customer_id="cus_end_user",
        stripe_subscription_id="sub_end_user_save",
        saved_outcome="PAUSED",
        commission_rate_bps=1000,
        cycles_total=3,
        cycles_billed=0,
        status="ACTIVE",
        created_at=now,
        updated_at=now,
    )
    fake_db = _MultiTenantFakeDb(
        tenants=[tenant],
        attributions=[unrelated_attr],
    )
    app.dependency_overrides[get_db] = lambda: fake_db

    async def _send_platform(event: dict) -> httpx.Response:
        raw = json.dumps(event).encode("utf-8")
        sig = _sign_stripe_payload(raw, TEST_PLATFORM_WEBHOOK_SECRET)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.post(
                "/api/webhook/stripe",
                content=raw,
                headers={"Stripe-Signature": sig},
            )

    r_billing_del = await _send_platform(
        {
            "id": "evt_plat_del",
            "type": "customer.subscription.deleted",
            "data": {"object": {"id": "sub_plat_del"}},
        }
    )
    assert r_billing_del.status_code == 200
    assert r_billing_del.json()["action_taken"] == "billing_updated"
    assert tenant.billing_status == "CANCELLED"
    assert unrelated_attr.status == "ACTIVE"

    # Unmatched sub_id falls through cleanly to Phase 4C attribution cancellation
    r_attr_del = await _send_platform(
        {
            "id": "evt_attr_del",
            "type": "customer.subscription.deleted",
            "data": {"object": {"id": "sub_end_user_save"}},
        }
    )
    assert r_attr_del.status_code == 200
    assert r_attr_del.json()["action_taken"] == "marked_churned"
    assert unrelated_attr.status == "CHURNED"
