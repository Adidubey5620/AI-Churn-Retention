"""Phase 4C tests — 10% Commission Stripe Webhook Ledger & Verified-Save Attribution."""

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
from app.services import commission
from app.utils.security import hash_api_key

TEST_RAW_KEY = "churn-rescue-phase4c-key"
TEST_WEBHOOK_SECRET = "whsec_test_phase4c_secret_12345"


def _make_tenant() -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        company_name="Phase 4C Co",
        api_key_hash=hash_api_key(TEST_RAW_KEY),
        allowed_origins=["http://localhost:3000"],
        stripe_connect=False,
        lite_price_id="price_1LitePhase4C",
        lite_plan_name="Lite Plan",
        lite_plan_price_usd=Decimal("29.00"),
        onboarding_url="https://cal.com/phase4c/onboarding",
        max_trial_extension_days=21,
        offer_policy={},
    )


def _make_subscription(
    *,
    sub_id: str = "sub_phase4c_001",
    status: str = "active",
    price_id: str = "price_pro_149",
    unit_amount: int = 14900,
) -> dict[str, object]:
    return {
        "id": sub_id,
        "status": status,
        "trial_end": None,
        "items": {
            "data": [
                {
                    "id": "si_phase4c_1",
                    "quantity": 1,
                    "price": {
                        "id": price_id,
                        "unit_amount": unit_amount,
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
    stripe_customer_id: str = "cus_Phase4C_01",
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


def _sign_stripe_payload(payload_bytes: bytes, secret: str) -> str:
    timestamp = int(time.time())
    signed_payload = f"{timestamp}.{payload_bytes.decode('utf-8')}".encode("utf-8")
    signature = hmac.new(
        secret.encode("utf-8"), signed_payload, hashlib.sha256
    ).hexdigest()
    return f"t={timestamp},v1={signature}"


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
        if op_name == "lt":
            return left_val < right_val
    return True


class _CommissionFakeDb:
    """In-memory AsyncSession supporting Tenant, ChurnSession, SavedAttribution, CommissionLedger."""

    def __init__(
        self,
        *,
        tenants: list[Tenant] | None = None,
        sessions: list[ChurnSession] | None = None,
        attributions: list[SavedAttribution] | None = None,
        ledger: list[CommissionLedger] | None = None,
        raise_integrity_on_next_commit: bool = False,
    ) -> None:
        self.tenants = list(tenants or [])
        self.sessions = list(sessions or [])
        self.attributions = list(attributions or [])
        self.ledger = list(ledger or [])
        self.pending: list[object] = []
        self.raise_integrity_on_next_commit = raise_integrity_on_next_commit
        self.rollbacks = 0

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
        if self.raise_integrity_on_next_commit:
            self.raise_integrity_on_next_commit = False
            raise IntegrityError("duplicate key value violates unique constraint", None, Exception("dup"))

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
        self.rollbacks += 1
        self.pending.clear()

    async def refresh(self, _obj: object) -> None:
        return None


@pytest.fixture(autouse=True)
def _cleanup(monkeypatch: pytest.MonkeyPatch):
    app.dependency_overrides.clear()
    if hasattr(app.state, "limiter"):
        app.state.limiter.reset()
    monkeypatch.setattr(settings, "STRIPE_WEBHOOK_SECRET", TEST_WEBHOOK_SECRET)
    yield
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 1. Verified-Save Attribution Creation vs. Cancel / STRIPE_ERROR Exclusion
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("intent", "suggested_action", "expected_outcome"),
    [
        ("OFFER_PAUSE", {"type": "pause", "pause_duration_months": 2}, "PAUSED"),
        (
            "OFFER_DISCOUNT",
            {"type": "discount", "discount_percent": 20, "discount_duration_months": 2},
            "DISCOUNTED",
        ),
        (
            "OFFER_DOWNSELL",
            {"type": "downsell", "target_plan_name": "Lite Plan", "target_plan_price_usd": 29.0},
            "DOWNGRADED",
        ),
        (
            "OFFER_TRIAL_EXTENSION",
            {"type": "trial_extension", "trial_extension_days": 14},
            "TRIAL_EXTENDED",
        ),
    ],
)
async def test_resolve_creates_active_attribution_only_on_verified_saves(
    intent: str,
    suggested_action: dict,
    expected_outcome: str,
):
    tenant = _make_tenant()
    sub_id = f"sub_save{expected_outcome.title().replace('_', '')}"
    sub_status = "trialing" if intent == "OFFER_TRIAL_EXTENSION" else "active"
    session = _make_session(
        tenant_id=tenant.id,
        intent=intent,
        suggested_action=suggested_action,
    )
    fake_db = _CommissionFakeDb(tenants=[tenant], sessions=[session])
    app.dependency_overrides[get_db] = lambda: fake_db

    sub = _make_subscription(sub_id=sub_id, status=sub_status)
    with (
        patch(
            "app.services.stripe_engine.stripe.Subscription.list_async",
            AsyncMock(return_value=SimpleNamespace(data=[sub])),
        ),
        patch(
            "app.services.stripe_engine.stripe.Subscription.retrieve_async",
            AsyncMock(return_value=sub),
        ),
        patch(
            "app.services.stripe_engine.stripe.Coupon.create_async",
            AsyncMock(return_value=SimpleNamespace(id="cpn_phase4c")),
        ),
        patch(
            "app.services.stripe_engine.stripe.Subscription.modify_async",
            AsyncMock(return_value={"id": sub_id}),
        ),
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
    assert resp.json()["outcome"] == expected_outcome
    assert resp.json()["session_status"] == "COMPLETED"
    assert len(fake_db.attributions) == 1
    attr = fake_db.attributions[0]
    assert attr.tenant_id == tenant.id
    assert attr.churn_session_id == session.id
    assert attr.stripe_subscription_id == sub_id
    assert attr.saved_outcome == expected_outcome
    assert attr.commission_rate_bps == 1000
    assert attr.cycles_total == 3
    assert attr.cycles_billed == 0
    assert attr.status == "ACTIVE"


@pytest.mark.asyncio
async def test_resolve_decline_and_stripe_error_do_not_create_attribution():
    tenant = _make_tenant()

    # Case 1: User declines offer -> CANCELLED -> zero attribution
    declined_session = _make_session(tenant_id=tenant.id, intent="OFFER_PAUSE")
    db_decline = _CommissionFakeDb(tenants=[tenant], sessions=[declined_session])
    app.dependency_overrides[get_db] = lambda: db_decline
    sub = _make_subscription(sub_id="sub_cancelNoAttr1")
    with (
        patch(
            "app.services.stripe_engine.stripe.Subscription.list_async",
            AsyncMock(return_value=SimpleNamespace(data=[sub])),
        ),
        patch(
            "app.services.stripe_engine.stripe.Subscription.modify_async",
            AsyncMock(return_value={"id": "sub_cancelNoAttr1"}),
        ),
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            r_decline = await client.post(
                f"/api/session/{declined_session.id}/resolve",
                headers={"X-Api-Key": TEST_RAW_KEY},
                json={"user_decision": "DECLINE"},
            )
    assert r_decline.status_code == 200
    assert r_decline.json()["outcome"] == "CANCELLED"
    assert len(db_decline.attributions) == 0

    # Case 2: Pause fails after retry -> fallback cancel -> STRIPE_ERROR -> zero attribution
    err_session = _make_session(tenant_id=tenant.id, intent="OFFER_PAUSE")
    db_err = _CommissionFakeDb(tenants=[tenant], sessions=[err_session])
    app.dependency_overrides[get_db] = lambda: db_err

    import stripe as stripe_sdk

    with (
        patch(
            "app.services.stripe_engine.stripe.Subscription.list_async",
            AsyncMock(return_value=SimpleNamespace(data=[sub])),
        ),
        patch("app.services.stripe_engine.asyncio.sleep", AsyncMock()),
        patch(
            "app.services.stripe_engine.stripe.Subscription.modify_async",
            AsyncMock(
                side_effect=[
                    stripe_sdk.APIError(message="Stripe 500", http_status=500),
                    stripe_sdk.APIError(message="Stripe 500 retry", http_status=500),
                    {"id": "sub_cancelNoAttr1"},
                ]
            ),
        ),
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            r_err = await client.post(
                f"/api/session/{err_session.id}/resolve",
                headers={"X-Api-Key": TEST_RAW_KEY},
                json={"user_decision": "ACCEPT"},
            )
    assert r_err.status_code == 200
    assert r_err.json()["session_status"] == "STRIPE_ERROR"
    assert len(db_err.attributions) == 0


# ---------------------------------------------------------------------------
# 2. Superseding Prior ACTIVE Attribution on Same Subscription
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_resolve_new_save_supersedes_prior_active_attribution():
    tenant = _make_tenant()
    prior_attr = SavedAttribution(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        churn_session_id=uuid.uuid4(),
        stripe_customer_id="cus_Phase4C_01",
        stripe_subscription_id="sub_shared123",
        saved_outcome="DISCOUNTED",
        commission_rate_bps=1000,
        cycles_total=3,
        cycles_billed=1,
        status="ACTIVE",
        created_at=datetime.now(tz=timezone.utc) - timedelta(days=30),
        updated_at=datetime.now(tz=timezone.utc) - timedelta(days=30),
    )
    new_session = _make_session(tenant_id=tenant.id, intent="OFFER_PAUSE")
    fake_db = _CommissionFakeDb(
        tenants=[tenant],
        sessions=[new_session],
        attributions=[prior_attr],
    )
    app.dependency_overrides[get_db] = lambda: fake_db

    sub = _make_subscription(sub_id="sub_shared123")
    with (
        patch(
            "app.services.stripe_engine.stripe.Subscription.list_async",
            AsyncMock(return_value=SimpleNamespace(data=[sub])),
        ),
        patch(
            "app.services.stripe_engine.stripe.Subscription.modify_async",
            AsyncMock(return_value={"id": "sub_shared123"}),
        ),
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/session/{new_session.id}/resolve",
                headers={"X-Api-Key": TEST_RAW_KEY},
                json={"user_decision": "ACCEPT"},
            )

    assert resp.status_code == 200
    assert prior_attr.status == "SUPERSEDED"
    active_attrs = [a for a in fake_db.attributions if a.status == "ACTIVE"]
    assert len(active_attrs) == 1
    assert active_attrs[0].churn_session_id == new_session.id
    assert active_attrs[0].cycles_billed == 0


# ---------------------------------------------------------------------------
# 3. Exact Decimal ROUND_HALF_UP Commission Math
# ---------------------------------------------------------------------------
def test_calculate_commission_cents_exact_decimal_round_half_up():
    assert commission.calculate_commission_cents(14900) == 1490
    assert commission.calculate_commission_cents(2900) == 290
    assert commission.calculate_commission_cents(10430) == 1043
    assert commission.calculate_commission_cents(995) == 100  # 99.5 -> 100 half-up
    assert commission.calculate_commission_cents(105) == 11   # 10.5 -> 11 half-up
    assert commission.calculate_commission_cents(104) == 10   # 10.4 -> 10
    assert commission.calculate_commission_cents(0) == 0


# ---------------------------------------------------------------------------
# 4. Signature Verification & Secret Configuration Guards
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_webhook_signature_validation_and_missing_secret(
    monkeypatch: pytest.MonkeyPatch,
):
    fake_db = _CommissionFakeDb()
    app.dependency_overrides[get_db] = lambda: fake_db
    payload = json.dumps({"id": "evt_sig1", "type": "invoice.payment_succeeded"}).encode()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Missing Stripe-Signature header -> 400
        r_missing = await client.post("/api/webhook/stripe", content=payload)
        assert r_missing.status_code == 400

        # Invalid Stripe-Signature -> 400
        r_bad = await client.post(
            "/api/webhook/stripe",
            content=payload,
            headers={"Stripe-Signature": "t=12345,v1=deadbeef"},
        )
        assert r_bad.status_code == 400

        # Empty webhook secret -> 503
        monkeypatch.setattr(settings, "STRIPE_WEBHOOK_SECRET", "")
        r_unconf = await client.post(
            "/api/webhook/stripe",
            content=payload,
            headers={"Stripe-Signature": "t=12345,v1=deadbeef"},
        )
        assert r_unconf.status_code == 503


# ---------------------------------------------------------------------------
# 5. $0 Invoice Deferral, 3-Cycle Billing Cap & Idempotency
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_webhook_zero_dollar_deferral_three_cycle_completion_and_duplicates():
    tenant = _make_tenant()
    attr = SavedAttribution(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        churn_session_id=uuid.uuid4(),
        stripe_customer_id="cus_Phase4C_01",
        stripe_subscription_id="sub_cycles_123",
        saved_outcome="PAUSED",
        commission_rate_bps=1000,
        cycles_total=3,
        cycles_billed=0,
        status="ACTIVE",
        created_at=datetime.now(tz=timezone.utc),
        updated_at=datetime.now(tz=timezone.utc),
    )
    fake_db = _CommissionFakeDb(tenants=[tenant], attributions=[attr])
    app.dependency_overrides[get_db] = lambda: fake_db

    async def _post_event(event: dict) -> httpx.Response:
        raw = json.dumps(event).encode("utf-8")
        sig = _sign_stripe_payload(raw, TEST_WEBHOOK_SECRET)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.post(
                "/api/webhook/stripe",
                content=raw,
                headers={"Stripe-Signature": sig},
            )

    # $0 pause invoice -> deferred, zero cycles consumed, zero ledger entries
    r_zero = await _post_event(
        {
            "id": "evt_zero_1",
            "type": "invoice.payment_succeeded",
            "data": {
                "object": {
                    "id": "in_zero_1",
                    "subscription": "sub_cycles_123",
                    "amount_paid": 0,
                    "currency": "usd",
                }
            },
        }
    )
    assert r_zero.status_code == 200
    assert r_zero.json() == {
        "received": True,
        "event_id": "evt_zero_1",
        "event_type": "invoice.payment_succeeded",
        "action_taken": "deferred_zero_invoice",
        "duplicate": False,
        "commission_due_cents": None,
    }
    assert attr.cycles_billed == 0
    assert len(fake_db.ledger) == 0

    # Cycle 1 paid invoice ($149.00 -> $14.90 = 1490 cents)
    r_c1 = await _post_event(
        {
            "id": "evt_paid_1",
            "type": "invoice.payment_succeeded",
            "data": {
                "object": {
                    "id": "in_paid_1",
                    "subscription": "sub_cycles_123",
                    "amount_paid": 14900,
                    "currency": "usd",
                }
            },
        }
    )
    assert r_c1.status_code == 200
    assert r_c1.json()["action_taken"] == "recorded"
    assert r_c1.json()["commission_due_cents"] == 1490
    assert attr.cycles_billed == 1
    assert attr.status == "ACTIVE"

    # Duplicate event replay (same stripe_event_id)
    r_dup_evt = await _post_event(
        {
            "id": "evt_paid_1",
            "type": "invoice.payment_succeeded",
            "data": {
                "object": {
                    "id": "in_paid_1",
                    "subscription": "sub_cycles_123",
                    "amount_paid": 14900,
                    "currency": "usd",
                }
            },
        }
    )
    assert r_dup_evt.status_code == 200
    assert r_dup_evt.json()["action_taken"] == "duplicate_ignored"
    assert r_dup_evt.json()["duplicate"] is True
    assert attr.cycles_billed == 1

    # Duplicate invoice under new event ID (same stripe_invoice_id)
    r_dup_inv = await _post_event(
        {
            "id": "evt_paid_1_retry",
            "type": "invoice.payment_succeeded",
            "data": {
                "object": {
                    "id": "in_paid_1",
                    "subscription": "sub_cycles_123",
                    "amount_paid": 14900,
                    "currency": "usd",
                }
            },
        }
    )
    assert r_dup_inv.status_code == 200
    assert r_dup_inv.json()["action_taken"] == "duplicate_ignored"
    assert r_dup_inv.json()["duplicate"] is True
    assert attr.cycles_billed == 1

    # Cycle 2 paid invoice
    r_c2 = await _post_event(
        {
            "id": "evt_paid_2",
            "type": "invoice.payment_succeeded",
            "data": {
                "object": {
                    "id": "in_paid_2",
                    "subscription": "sub_cycles_123",
                    "amount_paid": 14900,
                    "currency": "usd",
                }
            },
        }
    )
    assert r_c2.status_code == 200
    assert r_c2.json()["action_taken"] == "recorded"
    assert attr.cycles_billed == 2
    assert attr.status == "ACTIVE"

    # Cycle 3 paid invoice -> marks attribution COMPLETED
    r_c3 = await _post_event(
        {
            "id": "evt_paid_3",
            "type": "invoice.payment_succeeded",
            "data": {
                "object": {
                    "id": "in_paid_3",
                    "subscription": "sub_cycles_123",
                    "amount_paid": 14900,
                    "currency": "usd",
                }
            },
        }
    )
    assert r_c3.status_code == 200
    assert r_c3.json()["action_taken"] == "recorded"
    assert attr.cycles_billed == 3
    assert attr.status == "COMPLETED"
    assert [entry.cycle_number for entry in fake_db.ledger] == [1, 2, 3]

    # Cycle 4 paid invoice -> attribution is COMPLETED so ignored
    r_c4 = await _post_event(
        {
            "id": "evt_paid_4",
            "type": "invoice.payment_succeeded",
            "data": {
                "object": {
                    "id": "in_paid_4",
                    "subscription": "sub_cycles_123",
                    "amount_paid": 14900,
                    "currency": "usd",
                }
            },
        }
    )
    assert r_c4.status_code == 200
    assert r_c4.json()["action_taken"] == "ignored"
    assert len(fake_db.ledger) == 3


# ---------------------------------------------------------------------------
# 6. Stripe 2025+ Nested Subscription Extraction & IntegrityError Recovery
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_webhook_nested_stripe_2025_payload_and_integrity_fallback():
    tenant = _make_tenant()
    attr = SavedAttribution(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        churn_session_id=uuid.uuid4(),
        stripe_customer_id="cus_Phase4C_01",
        stripe_subscription_id="sub_nested_2025",
        saved_outcome="DOWNGRADED",
        commission_rate_bps=1000,
        cycles_total=3,
        cycles_billed=0,
        status="ACTIVE",
        created_at=datetime.now(tz=timezone.utc),
        updated_at=datetime.now(tz=timezone.utc),
    )
    fake_db = _CommissionFakeDb(tenants=[tenant], attributions=[attr])
    app.dependency_overrides[get_db] = lambda: fake_db

    # Unit checks for extract_subscription_id_from_invoice
    assert commission.extract_subscription_id_from_invoice({"subscription": "sub_top"}) == "sub_top"
    assert (
        commission.extract_subscription_id_from_invoice(
            {"parent": {"subscription_details": {"subscription": "sub_nest"}}}
        )
        == "sub_nest"
    )
    assert (
        commission.extract_subscription_id_from_invoice(
            {"lines": {"data": [{"parent": {"subscription_item_details": {"subscription": "sub_line"}}}]}}
        )
        == "sub_line"
    )

    nested_event = {
        "id": "evt_2025_nested",
        "type": "invoice.payment_succeeded",
        "data": {
            "object": {
                "id": "in_2025_nested",
                "amount_paid": 2900,
                "currency": "usd",
                "parent": {
                    "type": "subscription_details",
                    "subscription_details": {
                        "subscription": "sub_nested_2025",
                    },
                },
            }
        },
    }
    raw_nested = json.dumps(nested_event).encode("utf-8")
    sig_nested = _sign_stripe_payload(raw_nested, TEST_WEBHOOK_SECRET)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_nested = await client.post(
            "/api/webhook/stripe",
            content=raw_nested,
            headers={"Stripe-Signature": sig_nested},
        )
    assert r_nested.status_code == 200
    assert r_nested.json()["action_taken"] == "recorded"
    assert r_nested.json()["commission_due_cents"] == 290
    assert attr.cycles_billed == 1

    # Simulate DB unique race (IntegrityError on commit) -> graceful duplicate_ignored + rollback
    fake_db.raise_integrity_on_next_commit = True
    race_event = {
        "id": "evt_race_1",
        "type": "invoice.payment_succeeded",
        "data": {
            "object": {
                "id": "in_race_1",
                "subscription": "sub_nested_2025",
                "amount_paid": 2900,
                "currency": "usd",
            }
        },
    }
    raw_race = json.dumps(race_event).encode("utf-8")
    sig_race = _sign_stripe_payload(raw_race, TEST_WEBHOOK_SECRET)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_race = await client.post(
            "/api/webhook/stripe",
            content=raw_race,
            headers={"Stripe-Signature": sig_race},
        )
    assert r_race.status_code == 200
    assert r_race.json()["action_taken"] == "duplicate_ignored"
    assert r_race.json()["duplicate"] is True
    assert fake_db.rollbacks == 1


# ---------------------------------------------------------------------------
# 7. customer.subscription.deleted Early Churn Stop & Unhandled Event Types
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_webhook_subscription_deleted_marks_churned_and_stops_commissions():
    tenant = _make_tenant()
    attr = SavedAttribution(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        churn_session_id=uuid.uuid4(),
        stripe_customer_id="cus_Phase4C_01",
        stripe_subscription_id="sub_deleted_early",
        saved_outcome="TRIAL_EXTENDED",
        commission_rate_bps=1000,
        cycles_total=3,
        cycles_billed=1,
        status="ACTIVE",
        created_at=datetime.now(tz=timezone.utc),
        updated_at=datetime.now(tz=timezone.utc),
    )
    fake_db = _CommissionFakeDb(tenants=[tenant], attributions=[attr])
    app.dependency_overrides[get_db] = lambda: fake_db

    async def _post_event(event: dict) -> httpx.Response:
        raw = json.dumps(event).encode("utf-8")
        sig = _sign_stripe_payload(raw, TEST_WEBHOOK_SECRET)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.post(
                "/api/webhook/stripe",
                content=raw,
                headers={"Stripe-Signature": sig},
            )

    r_del = await _post_event(
        {
            "id": "evt_sub_del_1",
            "type": "customer.subscription.deleted",
            "data": {"object": {"id": "sub_deleted_early"}},
        }
    )
    assert r_del.status_code == 200
    assert r_del.json()["action_taken"] == "marked_churned"
    assert attr.status == "CHURNED"

    # Subsequent invoice for CHURNED subscription is ignored
    r_after = await _post_event(
        {
            "id": "evt_after_del",
            "type": "invoice.payment_succeeded",
            "data": {
                "object": {
                    "id": "in_after_del",
                    "subscription": "sub_deleted_early",
                    "amount_paid": 4900,
                    "currency": "usd",
                }
            },
        }
    )
    assert r_after.status_code == 200
    assert r_after.json()["action_taken"] == "ignored"
    assert len(fake_db.ledger) == 0

    # Unhandled Stripe event type cleanly acknowledged
    r_other = await _post_event(
        {
            "id": "evt_other_1",
            "type": "customer.updated",
            "data": {"object": {"id": "cus_Phase4C_01"}},
        }
    )
    assert r_other.status_code == 200
    assert r_other.json()["action_taken"] == "ignored"
    assert r_other.json()["duplicate"] is False
