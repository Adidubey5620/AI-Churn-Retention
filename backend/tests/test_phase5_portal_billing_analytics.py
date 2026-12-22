"""Phase 5 Step 5.6 tests — Platform billing checkout/portal, overview KPIs & ledger."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import jwt
import pytest
from sqlalchemy.sql.elements import BinaryExpression, BooleanClauseList
import stripe

from app.config import settings
from app.database import get_db
from app.main import app
from app.models.commission import CommissionLedger, SavedAttribution
from app.models.founder import FounderUser
from app.models.session import ChurnSession
from app.models.tenant import Tenant
from app.utils.security import hash_api_key

TEST_ISSUER = "https://clerk.churnrescue.test"
TEST_AZP = "https://app.churnrescue.test"
SAVED_OUTCOMES = {"PAUSED", "DISCOUNTED", "DOWNGRADED", "TRIAL_EXTENDED"}


def _generate_rsa_pem_pair() -> tuple[str, str]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    pub_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    return priv_pem, pub_pem


PRIVATE_KEY_PEM, PUBLIC_KEY_PEM = _generate_rsa_pem_pair()


def _sign_rs256(
    *,
    sub: str = "user_billing_a",
    email: str = "founder_a@acme.io",
    name: str = "Founder A",
) -> str:
    now = datetime.now(tz=timezone.utc)
    payload = {
        "sub": sub,
        "email": email,
        "name": name,
        "iss": TEST_ISSUER,
        "azp": TEST_AZP,
        "iat": int(now.timestamp()),
        "nbf": int((now - timedelta(seconds=5)).timestamp()),
        "exp": int((now + timedelta(minutes=15)).timestamp()),
    }
    return jwt.encode(payload, PRIVATE_KEY_PEM, algorithm="RS256")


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
        right_val = getattr(expr.right, "value", None)
        if getattr(expr.operator, "__name__", "") == "eq":
            return left_val == right_val
    return True


class _BillingAnalyticsFakeDb:
    """In-memory AsyncSession faithfully evaluating aggregates, sorting, and limits."""

    def __init__(
        self,
        *,
        tenants: list[Tenant] | None = None,
        founders: list[FounderUser] | None = None,
        sessions: list[ChurnSession] | None = None,
        attributions: list[SavedAttribution] | None = None,
        ledger: list[CommissionLedger] | None = None,
    ) -> None:
        self.tenants = list(tenants or [])
        self.founders = list(founders or [])
        self.sessions = list(sessions or [])
        self.attributions = list(attributions or [])
        self.ledger = list(ledger or [])
        self.commits = 0

    def _list_result(self, items: list[object]) -> SimpleNamespace:
        return SimpleNamespace(
            scalar_one_or_none=lambda: items[0] if items else None,
            scalars=lambda: SimpleNamespace(all=lambda: list(items)),
        )

    async def execute(self, stmt: object) -> SimpleNamespace:
        sql = str(stmt)
        sql_lower = sql.lower()
        where = getattr(stmt, "whereclause", None)
        limit_val = getattr(stmt, "_limit", None)

        if "FROM founder_users" in sql:
            matched_founders = [f for f in self.founders if _eval_where(f, where)]
            if "JOIN tenants" in sql:
                pairs = [
                    (f, t)
                    for f in matched_founders
                    for t in self.tenants
                    if t.id == f.tenant_id
                ]
                return SimpleNamespace(first=lambda: pairs[0] if pairs else None)
            return self._list_result(matched_founders)

        if "FROM tenants" in sql:
            return self._list_result([t for t in self.tenants if _eval_where(t, where)])

        if "FROM churn_sessions" in sql:
            matched = [s for s in self.sessions if _eval_where(s, where)]
            if "count(" in sql_lower:
                total = len(matched)
                completed = sum(1 for s in matched if s.status == "COMPLETED")
                saved = sum(1 for s in matched if s.outcome in SAVED_OUTCOMES)
                cancelled = sum(1 for s in matched if s.outcome == "CANCELLED")
                return SimpleNamespace(
                    one=lambda: (total, completed, saved, cancelled)
                )
            matched.sort(key=lambda s: s.created_at, reverse=True)
            if isinstance(limit_val, int):
                matched = matched[:limit_val]
            return self._list_result(matched)

        if "FROM saved_attributions" in sql:
            matched = [a for a in self.attributions if _eval_where(a, where)]
            if "count(" in sql_lower and "case when" in sql_lower:
                active = sum(1 for a in matched if a.status == "ACTIVE")
                completed = sum(1 for a in matched if a.status == "COMPLETED")
                churned = sum(1 for a in matched if a.status == "CHURNED")
                return SimpleNamespace(one=lambda: (active, completed, churned))
            if "count(" in sql_lower:
                return SimpleNamespace(scalar=lambda: len(matched))
            matched.sort(key=lambda a: a.created_at, reverse=True)
            if isinstance(limit_val, int):
                matched = matched[:limit_val]
            return self._list_result(matched)

        if "FROM commission_ledger" in sql:
            matched = [e for e in self.ledger if _eval_where(e, where)]
            if "sum(" in sql_lower:
                # Return Decimal to match PostgreSQL SUM() behavior under strict int schemas
                paid_sum = Decimal(sum(e.invoice_paid_cents for e in matched))
                comm_sum = Decimal(sum(e.commission_due_cents for e in matched))
                return SimpleNamespace(one=lambda: (paid_sum, comm_sum))
            matched.sort(key=lambda e: e.created_at, reverse=True)
            if isinstance(limit_val, int):
                matched = matched[:limit_val]
            return self._list_result(matched)

        return self._list_result([])

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        return None


def _make_tenant(
    *,
    company_name: str = "Acme Billing Co",
    allowed_origins: list[str] | None = None,
    stripe_connect_status: str = "NOT_CONNECTED",
    billing_customer_id: str | None = None,
    billing_subscription_id: str | None = None,
    billing_status: str = "INACTIVE",
) -> Tenant:
    now = datetime.now(tz=timezone.utc)
    return Tenant(
        id=uuid.uuid4(),
        company_name=company_name,
        api_key_hash=hash_api_key("cr_live_step56_secret"),
        api_key_prefix="cr_live_step56",
        allowed_origins=allowed_origins if allowed_origins is not None else [],
        stripe_connect=stripe_connect_status == "CONNECTED",
        stripe_account_id="acct_step56" if stripe_connect_status == "CONNECTED" else None,
        stripe_connect_status=stripe_connect_status,
        billing_customer_id=billing_customer_id,
        billing_subscription_id=billing_subscription_id,
        billing_status=billing_status,
        max_trial_extension_days=21,
        offer_policy={},
        created_at=now,
        updated_at=now,
    )


def _make_founder(tenant: Tenant, *, clerk_user_id: str = "user_billing_a") -> FounderUser:
    now = datetime.now(tz=timezone.utc)
    return FounderUser(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        clerk_user_id=clerk_user_id,
        email="founder_a@acme.io",
        full_name="Founder A",
        role="OWNER",
        created_at=now,
        updated_at=now,
    )


def _make_session(
    tenant: Tenant,
    *,
    status: str = "COMPLETED",
    outcome: str | None = "PAUSED",
    intent: str | None = "OFFER_PAUSE",
    created_at: datetime,
) -> ChurnSession:
    return ChurnSession(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        stripe_customer_id="cus_sub_01",
        subscription_tier="pro",
        last_active_date=created_at.date(),
        monthly_spend_usd=99.0,
        days_inactive=10,
        custom_context={},
        intent=intent,
        outcome=outcome,
        status=status,
        exchange_count=1,
        created_at=created_at,
        updated_at=created_at,
    )


@pytest.fixture(autouse=True)
def _cleanup_and_env(monkeypatch: pytest.MonkeyPatch):
    app.dependency_overrides.clear()
    if hasattr(app.state, "limiter"):
        app.state.limiter.reset()
    monkeypatch.setattr(settings, "CLERK_JWT_KEY", PUBLIC_KEY_PEM)
    monkeypatch.setattr(settings, "CLERK_JWKS_URL", "")
    monkeypatch.setattr(settings, "CLERK_ISSUER", TEST_ISSUER)
    monkeypatch.setattr(settings, "CLERK_AUTHORIZED_PARTIES", TEST_AZP)
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "sk_test_platform_123")
    monkeypatch.setattr(settings, "STRIPE_PLATFORM_PRICE_ID", "price_platform_pro_monthly")
    monkeypatch.setattr(settings, "FRONTEND_APP_URL", "https://app.churnrescue.test/")
    yield
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 1. Auth guards across all 4 new Step 5.6 endpoints
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_step56_endpoints_require_auth_and_provisioned_founder():
    fake_db = _BillingAnalyticsFakeDb()
    app.dependency_overrides[get_db] = lambda: fake_db
    unprovisioned_token = _sign_rs256(sub="user_unprovisioned_56")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for method, path in (
            ("POST", "/api/portal/billing/checkout"),
            ("POST", "/api/portal/billing/portal"),
            ("GET", "/api/portal/overview"),
            ("GET", "/api/portal/ledger"),
        ):
            r_401 = await client.request(method, path)
            assert r_401.status_code == 401

            r_403 = await client.request(
                method,
                path,
                headers={"Authorization": f"Bearer {unprovisioned_token}"},
            )
            assert r_403.status_code == 403


# ---------------------------------------------------------------------------
# 2. POST /api/portal/billing/checkout (503, create/reuse customer, 409, 502)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_billing_checkout_creates_reuses_customer_and_handles_guards(
    monkeypatch: pytest.MonkeyPatch,
):
    tenant = _make_tenant()
    founder = _make_founder(tenant)
    fake_db = _BillingAnalyticsFakeDb(tenants=[tenant], founders=[founder])
    app.dependency_overrides[get_db] = lambda: fake_db
    token = _sign_rs256(sub=founder.clerk_user_id)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Missing STRIPE_PLATFORM_PRICE_ID -> 503
        monkeypatch.setattr(settings, "STRIPE_PLATFORM_PRICE_ID", "")
        r_503 = await client.post(
            "/api/portal/billing/checkout",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_503.status_code == 503

        monkeypatch.setattr(
            settings, "STRIPE_PLATFORM_PRICE_ID", "price_platform_pro_monthly"
        )

        # First call creates platform customer and checkout session WITHOUT stripe_account
        with (
            patch(
                "app.services.billing.stripe.Customer.create_async",
                AsyncMock(return_value={"id": "cus_plat_new_1"}),
            ) as mock_cust,
            patch(
                "app.services.billing.stripe.checkout.Session.create_async",
                AsyncMock(
                    return_value={
                        "id": "cs_test_1",
                        "url": "https://checkout.stripe.com/pay/cs_test_1",
                    }
                ),
            ) as mock_checkout,
        ):
            r_first = await client.post(
                "/api/portal/billing/checkout",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert r_first.status_code == 200
            assert r_first.json() == {
                "session_id": "cs_test_1",
                "checkout_url": "https://checkout.stripe.com/pay/cs_test_1",
            }
            assert tenant.billing_customer_id == "cus_plat_new_1"
            assert "stripe_account" not in mock_cust.call_args.kwargs
            assert "stripe_account" not in mock_checkout.call_args.kwargs
            assert mock_checkout.call_args.kwargs["customer"] == "cus_plat_new_1"
            assert mock_checkout.call_args.kwargs["client_reference_id"] == str(tenant.id)
            assert mock_checkout.call_args.kwargs["metadata"] == {
                "tenant_id": str(tenant.id)
            }
            assert mock_checkout.call_args.kwargs["subscription_data"] == {
                "metadata": {"tenant_id": str(tenant.id)}
            }
            assert mock_checkout.call_args.kwargs["success_url"] == (
                "https://app.churnrescue.test/dashboard/billing?checkout=success&session_id={CHECKOUT_SESSION_ID}"
            )
            assert mock_checkout.call_args.kwargs["cancel_url"] == (
                "https://app.churnrescue.test/dashboard/billing?checkout=cancelled"
            )

        # Second call reuses persisted billing_customer_id without calling Customer.create_async
        with (
            patch(
                "app.services.billing.stripe.Customer.create_async",
                AsyncMock(),
            ) as mock_cust_unused,
            patch(
                "app.services.billing.stripe.checkout.Session.create_async",
                AsyncMock(
                    return_value={
                        "id": "cs_test_2",
                        "url": "https://checkout.stripe.com/pay/cs_test_2",
                    }
                ),
            ) as mock_checkout_2,
        ):
            r_second = await client.post(
                "/api/portal/billing/checkout",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert r_second.status_code == 200
            mock_cust_unused.assert_not_awaited()
            assert mock_checkout_2.call_args.kwargs["customer"] == "cus_plat_new_1"

        # StripeError -> 502 Bad Gateway
        with patch(
            "app.services.billing.stripe.checkout.Session.create_async",
            AsyncMock(side_effect=stripe.APIConnectionError("Stripe unreachable")),
        ):
            r_502 = await client.post(
                "/api/portal/billing/checkout",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert r_502.status_code == 502

        # Active subscription -> 409 Conflict
        tenant.billing_status = "ACTIVE"
        tenant.billing_subscription_id = "sub_plat_active_1"
        r_409 = await client.post(
            "/api/portal/billing/checkout",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_409.status_code == 409


# ---------------------------------------------------------------------------
# 3. POST /api/portal/billing/portal (400 missing customer, returns portal_url)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_billing_portal_requires_customer_and_omits_stripe_account():
    tenant = _make_tenant(
        stripe_connect_status="CONNECTED",
        billing_customer_id=None,
    )
    founder = _make_founder(tenant)
    fake_db = _BillingAnalyticsFakeDb(tenants=[tenant], founders=[founder])
    app.dependency_overrides[get_db] = lambda: fake_db
    token = _sign_rs256(sub=founder.clerk_user_id)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_400 = await client.post(
            "/api/portal/billing/portal",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_400.status_code == 400

        tenant.billing_customer_id = "cus_plat_portal_1"
        with patch(
            "app.services.billing.stripe.billing_portal.Session.create_async",
            AsyncMock(return_value={"url": "https://billing.stripe.com/session/bps_1"}),
        ) as mock_portal:
            r_ok = await client.post(
                "/api/portal/billing/portal",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert r_ok.status_code == 200
            assert r_ok.json() == {
                "portal_url": "https://billing.stripe.com/session/bps_1"
            }
            assert "stripe_account" not in mock_portal.call_args.kwargs
            assert mock_portal.call_args.kwargs == {
                "customer": "cus_plat_portal_1",
                "return_url": "https://app.churnrescue.test/dashboard/billing",
            }


# ---------------------------------------------------------------------------
# 4. GET /api/portal/overview KPIs, onboarding, ordering & cross-tenant isolation
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_portal_overview_empty_and_populated_with_strict_isolation():
    base_time = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    tenant_a = _make_tenant(
        company_name="Tenant A",
        allowed_origins=["https://app.tenanta.io"],
        stripe_connect_status="CONNECTED",
        billing_status="ACTIVE",
    )
    tenant_b = _make_tenant(company_name="Tenant B")
    founder_a = _make_founder(tenant_a, clerk_user_id="user_overview_a")

    # Start empty to verify 0.0 save_rate_percent and onboarding checklist
    fake_db = _BillingAnalyticsFakeDb(tenants=[tenant_a, tenant_b], founders=[founder_a])
    app.dependency_overrides[get_db] = lambda: fake_db
    token_a = _sign_rs256(sub="user_overview_a")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_empty = await client.get(
            "/api/portal/overview",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert r_empty.status_code == 200
        empty_body = r_empty.json()
        assert empty_body["total_sessions"] == 0
        assert empty_body["save_rate_percent"] == 0.0
        assert empty_body["total_retained_revenue_cents"] == 0
        assert empty_body["total_commission_due_cents"] == 0
        assert empty_body["onboarding"] == {
            "workspace_created": True,
            "stripe_connected": True,
            "billing_active": True,
            "origin_configured": True,
            "first_session_seen": False,
        }
        assert empty_body["recent_sessions"] == []

        # Populate 12 sessions for Tenant A (2 saved, 1 cancelled, 9 expired/active) + Tenant B data
        a_sessions = [
            _make_session(
                tenant_a,
                status="COMPLETED",
                outcome="PAUSED",
                intent="OFFER_PAUSE",
                created_at=base_time + timedelta(minutes=1),
            ),
            _make_session(
                tenant_a,
                status="COMPLETED",
                outcome="DOWNGRADED",
                intent="OFFER_DOWNSELL",
                created_at=base_time + timedelta(minutes=2),
            ),
            _make_session(
                tenant_a,
                status="COMPLETED",
                outcome="CANCELLED",
                intent="PROCESS_CANCEL",
                created_at=base_time + timedelta(minutes=3),
            ),
        ] + [
            _make_session(
                tenant_a,
                status="EXPIRED",
                outcome=None,
                intent=None,
                created_at=base_time + timedelta(minutes=4 + i),
            )
            for i in range(9)
        ]
        b_session = _make_session(
            tenant_b,
            status="COMPLETED",
            outcome="DISCOUNTED",
            intent="OFFER_DISCOUNT",
            created_at=base_time + timedelta(hours=5),
        )
        fake_db.sessions.extend(a_sessions + [b_session])

        attr_a = SavedAttribution(
            id=uuid.uuid4(),
            tenant_id=tenant_a.id,
            churn_session_id=a_sessions[0].id,
            stripe_customer_id="cus_a",
            stripe_subscription_id="sub_a1",
            saved_outcome="PAUSED",
            commission_rate_bps=1000,
            cycles_total=3,
            cycles_billed=1,
            status="ACTIVE",
            created_at=base_time,
            updated_at=base_time,
        )
        attr_b = SavedAttribution(
            id=uuid.uuid4(),
            tenant_id=tenant_b.id,
            churn_session_id=b_session.id,
            stripe_customer_id="cus_b",
            stripe_subscription_id="sub_b1",
            saved_outcome="DISCOUNTED",
            commission_rate_bps=1000,
            cycles_total=3,
            cycles_billed=1,
            status="ACTIVE",
            created_at=base_time,
            updated_at=base_time,
        )
        fake_db.attributions.extend([attr_a, attr_b])
        fake_db.ledger.extend(
            [
                CommissionLedger(
                    id=uuid.uuid4(),
                    attribution_id=attr_a.id,
                    tenant_id=tenant_a.id,
                    stripe_subscription_id="sub_a1",
                    stripe_event_id="evt_ov_a1",
                    stripe_invoice_id="in_ov_a1",
                    currency="usd",
                    invoice_paid_cents=14900,
                    commission_rate_bps=1000,
                    commission_due_cents=1490,
                    cycle_number=1,
                    created_at=base_time,
                ),
                CommissionLedger(
                    id=uuid.uuid4(),
                    attribution_id=attr_b.id,
                    tenant_id=tenant_b.id,
                    stripe_subscription_id="sub_b1",
                    stripe_event_id="evt_ov_b1",
                    stripe_invoice_id="in_ov_b1",
                    currency="usd",
                    invoice_paid_cents=99900,
                    commission_rate_bps=1000,
                    commission_due_cents=9990,
                    cycle_number=1,
                    created_at=base_time,
                ),
            ]
        )

        r_pop = await client.get(
            "/api/portal/overview",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert r_pop.status_code == 200
        pop = r_pop.json()
        assert pop["total_sessions"] == 12
        assert pop["completed_sessions"] == 3
        assert pop["saved_sessions"] == 2
        assert pop["cancelled_sessions"] == 1
        assert pop["save_rate_percent"] == 66.7
        assert pop["active_attributions"] == 1
        assert pop["total_retained_revenue_cents"] == 14900
        assert pop["total_commission_due_cents"] == 1490
        assert pop["onboarding"]["first_session_seen"] is True
        # Latest 10 sessions only, newest first, never includes Tenant B's session
        assert len(pop["recent_sessions"]) == 10
        assert pop["recent_sessions"][0]["id"] == str(a_sessions[-1].id)
        assert str(b_session.id) not in [s["id"] for s in pop["recent_sessions"]]


# ---------------------------------------------------------------------------
# 5. GET /api/portal/ledger summary, status counts, limit & cross-tenant isolation
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_portal_ledger_summary_ordering_limit_and_isolation():
    base_time = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
    tenant_a = _make_tenant(company_name="Ledger A")
    tenant_b = _make_tenant(company_name="Ledger B")
    founder_a = _make_founder(tenant_a, clerk_user_id="user_ledger_a")

    attr_active = SavedAttribution(
        id=uuid.uuid4(),
        tenant_id=tenant_a.id,
        churn_session_id=uuid.uuid4(),
        stripe_customer_id="cus_la_1",
        stripe_subscription_id="sub_la_1",
        saved_outcome="PAUSED",
        commission_rate_bps=1000,
        cycles_total=3,
        cycles_billed=1,
        status="ACTIVE",
        created_at=base_time + timedelta(minutes=1),
        updated_at=base_time + timedelta(minutes=1),
    )
    attr_completed = SavedAttribution(
        id=uuid.uuid4(),
        tenant_id=tenant_a.id,
        churn_session_id=uuid.uuid4(),
        stripe_customer_id="cus_la_2",
        stripe_subscription_id="sub_la_2",
        saved_outcome="DISCOUNTED",
        commission_rate_bps=1000,
        cycles_total=3,
        cycles_billed=3,
        status="COMPLETED",
        created_at=base_time + timedelta(minutes=2),
        updated_at=base_time + timedelta(minutes=2),
    )
    attr_churned = SavedAttribution(
        id=uuid.uuid4(),
        tenant_id=tenant_a.id,
        churn_session_id=uuid.uuid4(),
        stripe_customer_id="cus_la_3",
        stripe_subscription_id="sub_la_3",
        saved_outcome="TRIAL_EXTENDED",
        commission_rate_bps=1000,
        cycles_total=3,
        cycles_billed=0,
        status="CHURNED",
        created_at=base_time + timedelta(minutes=3),
        updated_at=base_time + timedelta(minutes=3),
    )
    attr_other_tenant = SavedAttribution(
        id=uuid.uuid4(),
        tenant_id=tenant_b.id,
        churn_session_id=uuid.uuid4(),
        stripe_customer_id="cus_lb_1",
        stripe_subscription_id="sub_lb_1",
        saved_outcome="PAUSED",
        commission_rate_bps=1000,
        cycles_total=3,
        cycles_billed=1,
        status="ACTIVE",
        created_at=base_time + timedelta(minutes=10),
        updated_at=base_time + timedelta(minutes=10),
    )

    entry_1 = CommissionLedger(
        id=uuid.uuid4(),
        attribution_id=attr_active.id,
        tenant_id=tenant_a.id,
        stripe_subscription_id="sub_la_1",
        stripe_event_id="evt_l_1",
        stripe_invoice_id="in_l_1",
        currency="usd",
        invoice_paid_cents=10000,
        commission_rate_bps=1000,
        commission_due_cents=1000,
        cycle_number=1,
        created_at=base_time + timedelta(minutes=1),
    )
    entry_2 = CommissionLedger(
        id=uuid.uuid4(),
        attribution_id=attr_completed.id,
        tenant_id=tenant_a.id,
        stripe_subscription_id="sub_la_2",
        stripe_event_id="evt_l_2",
        stripe_invoice_id="in_l_2",
        currency="usd",
        invoice_paid_cents=5000,
        commission_rate_bps=1000,
        commission_due_cents=500,
        cycle_number=3,
        created_at=base_time + timedelta(minutes=5),
    )
    entry_other_tenant = CommissionLedger(
        id=uuid.uuid4(),
        attribution_id=attr_other_tenant.id,
        tenant_id=tenant_b.id,
        stripe_subscription_id="sub_lb_1",
        stripe_event_id="evt_l_other",
        stripe_invoice_id="in_l_other",
        currency="usd",
        invoice_paid_cents=77700,
        commission_rate_bps=1000,
        commission_due_cents=7770,
        cycle_number=1,
        created_at=base_time + timedelta(minutes=10),
    )

    fake_db = _BillingAnalyticsFakeDb(
        tenants=[tenant_a, tenant_b],
        founders=[founder_a],
        attributions=[attr_active, attr_completed, attr_churned, attr_other_tenant],
        ledger=[entry_1, entry_2, entry_other_tenant],
    )
    app.dependency_overrides[get_db] = lambda: fake_db
    token_a = _sign_rs256(sub="user_ledger_a")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_full = await client.get(
            "/api/portal/ledger",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert r_full.status_code == 200
        body = r_full.json()
        assert body["summary"] == {
            "total_invoice_paid_cents": 15000,
            "total_commission_due_cents": 1500,
            "active_attributions_count": 1,
            "completed_attributions_count": 1,
            "churned_attributions_count": 1,
        }
        assert [a["id"] for a in body["attributions"]] == [
            str(attr_churned.id),
            str(attr_completed.id),
            str(attr_active.id),
        ]
        assert [e["id"] for e in body["entries"]] == [str(entry_2.id), str(entry_1.id)]

        # limit param respected (summary stays full-tenant totals, lists capped to limit)
        r_limited = await client.get(
            "/api/portal/ledger?limit=1",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert r_limited.status_code == 200
        limited_body = r_limited.json()
        assert limited_body["summary"]["total_commission_due_cents"] == 1500
        assert len(limited_body["attributions"]) == 1
        assert limited_body["attributions"][0]["id"] == str(attr_churned.id)
        assert len(limited_body["entries"]) == 1
        assert limited_body["entries"][0]["id"] == str(entry_2.id)

        # Out-of-bounds limit rejected with 422
        for bad_limit in (0, 201):
            r_bad = await client.get(
                f"/api/portal/ledger?limit={bad_limit}",
                headers={"Authorization": f"Bearer {token_a}"},
            )
            assert r_bad.status_code == 422


# ---------------------------------------------------------------------------
# 6. POST /api/portal/billing/sync (StripeObject, idempotency, 403, fallback)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_billing_sync_with_session_id_is_idempotent_and_rejects_foreign_tenant():
    tenant_a = _make_tenant(billing_status="INACTIVE")
    tenant_b = _make_tenant(billing_status="INACTIVE")
    founder_a = _make_founder(tenant_a, clerk_user_id="user_sync_a")
    fake_db = _BillingAnalyticsFakeDb(tenants=[tenant_a, tenant_b], founders=[founder_a])
    app.dependency_overrides[get_db] = lambda: fake_db
    token_a = _sign_rs256(sub="user_sync_a")

    completed_stripe_session = stripe.StripeObject.construct_from(
        {
            "id": "cs_test_sync_ok_1",
            "mode": "subscription",
            "status": "complete",
            "payment_status": "paid",
            "customer": "cus_plat_sync_a",
            "client_reference_id": str(tenant_a.id),
            "metadata": {"tenant_id": str(tenant_a.id)},
            "subscription": {
                "id": "sub_plat_sync_a",
                "status": "active",
            },
        },
        None,
    )
    foreign_stripe_session = stripe.StripeObject.construct_from(
        {
            "id": "cs_test_sync_foreign",
            "mode": "subscription",
            "status": "complete",
            "payment_status": "paid",
            "customer": "cus_plat_sync_b",
            "client_reference_id": str(tenant_b.id),
            "metadata": {"tenant_id": str(tenant_b.id)},
            "subscription": "sub_plat_sync_b",
        },
        None,
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        with patch(
            "app.services.billing.stripe.checkout.Session.retrieve_async",
            AsyncMock(return_value=completed_stripe_session),
        ) as mock_retrieve:
            r_first = await client.post(
                "/api/portal/billing/sync",
                json={"session_id": "cs_test_sync_ok_1"},
                headers={"Authorization": f"Bearer {token_a}"},
            )
            assert r_first.status_code == 200
            assert r_first.json() == {
                "synced": True,
                "billing_status": "ACTIVE",
                "billing_customer_id": "cus_plat_sync_a",
                "billing_subscription_id": "sub_plat_sync_a",
                "detail": "Platform billing is active.",
            }
            assert "stripe_account" not in mock_retrieve.call_args.kwargs
            assert fake_db.commits == 1

            # Calling sync a second time is cleanly idempotent (0 extra commits)
            r_second = await client.post(
                "/api/portal/billing/sync",
                json={"session_id": "cs_test_sync_ok_1"},
                headers={"Authorization": f"Bearer {token_a}"},
            )
            assert r_second.status_code == 200
            assert r_second.json()["synced"] is True
            assert r_second.json()["billing_status"] == "ACTIVE"
            assert fake_db.commits == 1

        # Foreign tenant session_id -> 403 Forbidden
        with patch(
            "app.services.billing.stripe.checkout.Session.retrieve_async",
            AsyncMock(return_value=foreign_stripe_session),
        ):
            r_403 = await client.post(
                "/api/portal/billing/sync",
                json={"session_id": "cs_test_sync_foreign"},
                headers={"Authorization": f"Bearer {token_a}"},
            )
            assert r_403.status_code == 403


@pytest.mark.asyncio
async def test_billing_sync_without_session_id_recovers_active_subscription():
    tenant = _make_tenant(
        billing_customer_id="cus_plat_recover_1",
        billing_subscription_id=None,
        billing_status="INACTIVE",
    )
    founder = _make_founder(tenant, clerk_user_id="user_sync_fallback")
    fake_db = _BillingAnalyticsFakeDb(tenants=[tenant], founders=[founder])
    app.dependency_overrides[get_db] = lambda: fake_db
    token = _sign_rs256(sub="user_sync_fallback")

    active_sub = stripe.StripeObject.construct_from(
        {
            "id": "sub_plat_recover_1",
            "status": "active",
            "metadata": {"tenant_id": str(tenant.id)},
        },
        None,
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        with patch(
            "app.services.billing.stripe.Subscription.list_async",
            AsyncMock(return_value=SimpleNamespace(data=[active_sub])),
        ) as mock_sub_list:
            r_sync = await client.post(
                "/api/portal/billing/sync",
                json={},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert r_sync.status_code == 200
            assert r_sync.json()["synced"] is True
            assert r_sync.json()["billing_status"] == "ACTIVE"
            assert r_sync.json()["billing_subscription_id"] == "sub_plat_recover_1"
            assert tenant.billing_status == "ACTIVE"
            assert "stripe_account" not in mock_sub_list.call_args.kwargs
