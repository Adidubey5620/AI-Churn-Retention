"""Phase 5 Step 5.6b tests — Complexity, concurrency, fail-closed Stripe & rate limits."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import jwt
import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql.elements import BinaryExpression
import stripe

from app.config import settings
from app.database import get_db
from app.main import app
from app.models.founder import FounderUser
from app.models.session import ChurnSession, SessionMessage
from app.models.tenant import Tenant
from app.schemas.intent import ChurnIntent
from app.services import stripe_engine
from app.utils.clerk_auth import ClerkClaims, get_current_clerk_claims, get_current_founder
from app.utils.security import get_current_tenant, hash_api_key

TEST_ISSUER = "https://clerk.churnrescue.test"
TEST_AZP = "https://app.churnrescue.test"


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


def _sign_rs256(sub: str = "user_hardening_1") -> str:
    now = datetime.now(tz=timezone.utc)
    return jwt.encode(
        {
            "sub": sub,
            "email": "founder@hardening.test",
            "iss": TEST_ISSUER,
            "azp": TEST_AZP,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=15)).timestamp()),
        },
        PRIVATE_KEY_PEM,
        algorithm="RS256",
    )


def _eval_tenant_where(tenant: Tenant, expr: object) -> bool:
    if expr is None or not isinstance(expr, BinaryExpression):
        return True
    left_key = getattr(expr.left, "key", None)
    if left_key != "api_key_prefix":
        return True
    op_name = getattr(expr.operator, "__name__", "")
    if op_name == "in_op":
        values = getattr(expr.right, "value", ()) or ()
        return tenant.api_key_prefix in values
    if op_name == "is_":
        right_val = getattr(expr.right, "value", None)
        return tenant.api_key_prefix is right_val
    return True


class _HardeningFakeDb:
    """In-memory AsyncSession capturing compiled Postgres SQL and supporting prefix/JOIN/FOR UPDATE."""

    def __init__(
        self,
        *,
        tenants: list[Tenant] | None = None,
        founders: list[FounderUser] | None = None,
        sessions: list[ChurnSession] | None = None,
    ) -> None:
        self.tenants = list(tenants or [])
        self.founders = list(founders or [])
        self.sessions = list(sessions or [])
        self.executed_sql: list[str] = []
        self.pending: list[object] = []

    async def execute(self, stmt: object) -> SimpleNamespace:
        compiled_sql = str(
            stmt.compile(dialect=postgresql.dialect())  # type: ignore[attr-defined]
        )
        self.executed_sql.append(compiled_sql)
        where = getattr(stmt, "whereclause", None)

        if "FROM founder_users" in compiled_sql and "JOIN tenants" in compiled_sql:
            target_sub = getattr(getattr(where, "right", None), "value", None)
            pairs = [
                (f, t)
                for f in self.founders
                for t in self.tenants
                if t.id == f.tenant_id and (target_sub is None or f.clerk_user_id == target_sub)
            ]
            return SimpleNamespace(first=lambda: pairs[0] if pairs else None)

        if "FROM founder_users" in compiled_sql:
            target_sub = getattr(getattr(where, "right", None), "value", None)
            matched = [
                f
                for f in self.founders
                if target_sub is None or f.clerk_user_id == target_sub
            ]
            return SimpleNamespace(
                scalar_one_or_none=lambda: matched[0] if matched else None,
                scalars=lambda: SimpleNamespace(all=lambda: matched),
            )

        if "FROM tenants" in compiled_sql:
            matched = [t for t in self.tenants if _eval_tenant_where(t, where)]
            return SimpleNamespace(
                scalar_one_or_none=lambda: matched[0] if matched else None,
                scalars=lambda: SimpleNamespace(all=lambda: matched),
            )

        if "FROM churn_sessions" in compiled_sql:
            return SimpleNamespace(
                scalar_one_or_none=lambda: self.sessions[0] if self.sessions else None,
                scalars=lambda: SimpleNamespace(all=lambda: list(self.sessions)),
            )

        if "FROM saved_attributions" in compiled_sql:
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))

        return SimpleNamespace(
            scalar_one_or_none=lambda: None,
            scalars=lambda: SimpleNamespace(all=lambda: []),
        )

    def add(self, obj: object) -> None:
        if getattr(obj, "id", None) is None:
            setattr(obj, "id", uuid.uuid4())
        if isinstance(obj, Tenant):
            if getattr(obj, "stripe_connect_status", None) is None:
                obj.stripe_connect_status = "NOT_CONNECTED"
            if getattr(obj, "billing_status", None) is None:
                obj.billing_status = "INACTIVE"
        if isinstance(obj, FounderUser) and getattr(obj, "role", None) is None:
            obj.role = "OWNER"
        self.pending.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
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
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "SESSION_RATE_LIMIT", "30/minute")
    monkeypatch.setattr(settings, "WORKSPACE_RATE_LIMIT", "10/minute")
    monkeypatch.setattr(settings, "CLERK_JWT_KEY", PUBLIC_KEY_PEM)
    monkeypatch.setattr(settings, "CLERK_JWKS_URL", "")
    monkeypatch.setattr(settings, "CLERK_ISSUER", TEST_ISSUER)
    monkeypatch.setattr(settings, "CLERK_AUTHORIZED_PARTIES", TEST_AZP)
    yield
    if hasattr(app.state, "limiter"):
        app.state.limiter.reset()
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 1. Indexed prefix API key lookup (16-char live, 12-char dev, legacy None)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_indexed_prefix_api_key_lookup_narrows_candidates_and_handles_legacy():
    live_key = "cr_live_1234567890abcdef_secret"
    dev_key = "dev-key-1234-full-secret"
    legacy_key = "legacy-key-no-prefix-1234"
    other_key = "cr_live_zzzzzzzzzzzzzzzz_other"

    live_tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Live Co",
        api_key_hash=hash_api_key(live_key),
        api_key_prefix=live_key[:16],
        allowed_origins=["https://live.example.com"],
    )
    dev_tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Dev Co",
        api_key_hash=hash_api_key(dev_key),
        api_key_prefix=dev_key[:12],
        allowed_origins=["http://localhost:3000"],
    )
    legacy_tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Legacy Co",
        api_key_hash=hash_api_key(legacy_key),
        api_key_prefix=None,
        allowed_origins=["https://legacy.example.com"],
    )
    unrelated_tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Unrelated Co",
        api_key_hash=hash_api_key(other_key),
        api_key_prefix=other_key[:16],
        allowed_origins=["*"],
    )

    fake_db = _HardeningFakeDb(
        tenants=[unrelated_tenant, live_tenant, dev_tenant, legacy_tenant]
    )

    # 1a. Live 16-char prefix matches in 1 DB query (no fallback needed)
    with patch(
        "app.utils.security.verify_api_key_async",
        new=AsyncMock(return_value=True),
    ) as mock_verify:
        resolved = await get_current_tenant(x_api_key=live_key, origin=None, db=fake_db)  # type: ignore[arg-type]
        assert resolved.id == live_tenant.id
        assert len(fake_db.executed_sql) == 1
        assert "api_key_prefix IN" in fake_db.executed_sql[0]
        assert mock_verify.await_count == 1

    # 1b. Dev 12-char prefix matches in 1 DB query
    fake_db.executed_sql.clear()
    resolved_dev = await get_current_tenant(x_api_key=dev_key, origin=None, db=fake_db)  # type: ignore[arg-type]
    assert resolved_dev.id == dev_tenant.id
    assert len(fake_db.executed_sql) == 1

    # 1c. Legacy api_key_prefix=None falls back cleanly on second query
    fake_db.executed_sql.clear()
    resolved_legacy = await get_current_tenant(x_api_key=legacy_key, origin=None, db=fake_db)  # type: ignore[arg-type]
    assert resolved_legacy.id == legacy_tenant.id
    assert len(fake_db.executed_sql) == 2
    assert "api_key_prefix IS NULL" in fake_db.executed_sql[1]


# ---------------------------------------------------------------------------
# 2. Single-JOIN get_current_founder() executes 1 SQL JOIN query
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_single_join_get_current_founder_executes_one_query():
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Join Co",
        api_key_hash="hash",
        api_key_prefix="cr_live_join1234",
        allowed_origins=[],
    )
    founder = FounderUser(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        clerk_user_id="user_join_1",
        email="owner@join.co",
        role="OWNER",
    )
    fake_db = _HardeningFakeDb(tenants=[tenant], founders=[founder])

    resolved_founder, resolved_tenant = await get_current_founder(
        claims=ClerkClaims(clerk_user_id="user_join_1"),
        db=fake_db,  # type: ignore[arg-type]
    )
    assert resolved_founder.id == founder.id
    assert resolved_tenant.id == tenant.id
    assert len(fake_db.executed_sql) == 1
    assert "JOIN tenants" in fake_db.executed_sql[0]


# ---------------------------------------------------------------------------
# 3. Fail-closed stripe_account guard in production & disconnected states
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_fail_closed_stripe_account_guard_blocks_unconnected_production(
    monkeypatch: pytest.MonkeyPatch,
):
    raw_key = "cr_live_guard_test_12345"
    now = datetime.now(tz=timezone.utc)
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Prod Guard Co",
        api_key_hash=hash_api_key(raw_key),
        api_key_prefix=raw_key[:16],
        allowed_origins=["https://app.guard.test"],
        stripe_account_id=None,
        stripe_connect_status="NOT_CONNECTED",
    )
    session = ChurnSession(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        stripe_customer_id="cus_guard01",
        subscription_tier="pro",
        last_active_date=now.date(),
        monthly_spend_usd=99.0,
        days_inactive=20,
        custom_context={},
        intent="OFFER_PAUSE",
        status="PENDING_USER_DECISION",
        exchange_count=1,
        expires_at=now + timedelta(minutes=15),
        messages=[
            SessionMessage(
                id=uuid.uuid4(),
                role="assistant",
                content="Pause?",
                created_at=now,
                gemini_raw={
                    "classification": {
                        "intent": "OFFER_PAUSE",
                        "confidence": 0.95,
                        "churn_reason_summary": "Break",
                        "suggested_action": {"type": "pause", "pause_duration_months": 2},
                    }
                },
            )
        ],
    )
    fake_db = _HardeningFakeDb(tenants=[tenant], sessions=[session])
    app.dependency_overrides[get_db] = lambda: fake_db

    # In production with NOT_CONNECTED -> 403 and zero Stripe SDK calls
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with patch(
        "app.services.stripe_engine.stripe.Subscription.list_async",
        AsyncMock(),
    ) as mock_list:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            r_prod = await client.post(
                f"/api/session/{session.id}/resolve",
                headers={"X-Api-Key": raw_key},
                json={"user_decision": "ACCEPT"},
            )
        assert r_prod.status_code == 403
        assert "Stripe Connect" in r_prod.json()["detail"]
        mock_list.assert_not_awaited()

    # DISCONNECTED tenant is blocked even in development
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    tenant.stripe_connect_status = "DISCONNECTED"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_disc = await client.post(
            f"/api/session/{session.id}/resolve",
            headers={"X-Api-Key": raw_key},
            json={"user_decision": "ACCEPT"},
        )
    assert r_disc.status_code == 403


# ---------------------------------------------------------------------------
# 4. Row lock (FOR UPDATE) & deterministic Stripe idempotency keys
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_resolve_uses_for_update_lock_and_deterministic_idempotency_keys():
    raw_key = "cr_live_lock_test_123456"
    now = datetime.now(tz=timezone.utc)
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Lock Co",
        api_key_hash=hash_api_key(raw_key),
        api_key_prefix=raw_key[:16],
        allowed_origins=["https://app.lock.test"],
        stripe_account_id="acct_lock_1",
        stripe_connect_status="CONNECTED",
    )
    session = ChurnSession(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        stripe_customer_id="cus_lock01",
        stripe_subscription_id="sub_Lock01",
        subscription_tier="pro",
        last_active_date=now.date(),
        monthly_spend_usd=99.0,
        days_inactive=20,
        custom_context={},
        intent="OFFER_PAUSE",
        status="PENDING_USER_DECISION",
        exchange_count=1,
        expires_at=now + timedelta(minutes=15),
        messages=[
            SessionMessage(
                id=uuid.uuid4(),
                role="assistant",
                content="Pause?",
                created_at=now,
                gemini_raw={
                    "classification": {
                        "intent": "OFFER_PAUSE",
                        "confidence": 0.95,
                        "churn_reason_summary": "Break",
                        "suggested_action": {"type": "pause", "pause_duration_months": 2},
                    }
                },
            )
        ],
    )
    fake_db = _HardeningFakeDb(tenants=[tenant], sessions=[session])
    app.dependency_overrides[get_db] = lambda: fake_db

    with patch(
        "app.services.stripe_engine.stripe.Subscription.modify_async",
        AsyncMock(return_value=SimpleNamespace(id="sub_Lock01")),
    ) as mock_modify:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            r_ok = await client.post(
                f"/api/session/{session.id}/resolve",
                headers={"X-Api-Key": raw_key},
                json={"user_decision": "ACCEPT"},
            )
        assert r_ok.status_code == 200
        assert any(
            "FROM churn_sessions" in sql and "FOR UPDATE" in sql
            for sql in fake_db.executed_sql
        )
        assert mock_modify.call_args.kwargs["idempotency_key"] == f"{session.id}:pause"

    # Verify execute_discount distinct :coupon / :sub keys and fallback :fallback_cancel
    with (
        patch(
            "app.services.stripe_engine.stripe.Coupon.create_async",
            AsyncMock(return_value=SimpleNamespace(id="cpn_idem_1")),
        ) as mock_coupon,
        patch(
            "app.services.stripe_engine.stripe.Subscription.modify_async",
            AsyncMock(return_value=SimpleNamespace(id="sub_Lock01")),
        ) as mock_sub_mod,
    ):
        await stripe_engine.execute_discount(
            "sub_Lock01",
            20,
            2,
            stripe_account="acct_lock_1",
            idempotency_key="cr:req_1:accept",
        )
        assert mock_coupon.call_args.kwargs["idempotency_key"] == "cr:req_1:accept:coupon"
        assert mock_sub_mod.call_args.kwargs["idempotency_key"] == "cr:req_1:accept:sub"

        # Omitting idempotency_key omits it completely
        mock_coupon.reset_mock()
        mock_sub_mod.reset_mock()
        await stripe_engine.execute_discount("sub_Lock01", 20, 2)
        assert "idempotency_key" not in mock_coupon.call_args.kwargs
        assert "idempotency_key" not in mock_sub_mod.call_args.kwargs

    with patch(
        "app.services.stripe_engine.stripe.Subscription.modify_async",
        AsyncMock(
            side_effect=[
                stripe.InvalidRequestError("bad request", param="pause_collection"),
                SimpleNamespace(id="sub_Lock01"),
            ]
        ),
    ) as mock_fb:
        fb_res = await stripe_engine.resolve_stripe_action(
            session_id="sess-123",
            stripe_customer_id="cus_lock01",
            existing_subscription_id="sub_Lock01",
            intent=ChurnIntent.OFFER_PAUSE,
            user_decision="ACCEPT",
            idempotency_key="cr:sess-123:accept",
        )
        assert fb_res.session_status == "STRIPE_ERROR"
        assert fb_res.stripe_action_taken == "fallback_cancel_at_period_end"
        assert (
            mock_fb.call_args_list[1].kwargs["idempotency_key"]
            == "cr:sess-123:accept:fallback_cancel"
        )


# ---------------------------------------------------------------------------
# 5. slowapi rate limiting enforces limits and returns 429
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_slowapi_rate_limiter_enforces_429_on_session_and_workspace(
    monkeypatch: pytest.MonkeyPatch,
):
    raw_key = "cr_live_ratelimit_12345"
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Rate Limit Co",
        api_key_hash=hash_api_key(raw_key),
        api_key_prefix=raw_key[:16],
        allowed_origins=["https://app.rate.test"],
    )
    fake_db = _HardeningFakeDb(tenants=[tenant])
    app.dependency_overrides[get_db] = lambda: fake_db
    app.dependency_overrides[get_current_clerk_claims] = lambda: ClerkClaims(
        clerk_user_id="user_ratelimit_1",
        email="rate@test.io",
    )

    monkeypatch.setattr(settings, "SESSION_RATE_LIMIT", "2/minute")
    monkeypatch.setattr(settings, "WORKSPACE_RATE_LIMIT", "1/minute")

    payload = {
        "stripe_customer_id": "cus_rate01",
        "subscription_tier": "pro",
        "last_active_date": "2026-12-01",
        "monthly_spend_usd": 49.0,
    }

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for _ in range(2):
            r_ok = await client.post(
                "/api/session/start",
                headers={"X-Api-Key": raw_key},
                json=payload,
            )
            assert r_ok.status_code == 201

        r_429_session = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key},
            json=payload,
        )
        assert r_429_session.status_code == 429

        r_ws_1 = await client.post(
            "/api/auth/workspace",
            json={"company_name": "RL Workspace", "email": "rate@test.io"},
        )
        assert r_ws_1.status_code == 201

        r_429_ws = await client.post(
            "/api/auth/workspace",
            json={"company_name": "RL Workspace 2", "email": "rate@test.io"},
        )
        assert r_429_ws.status_code == 429
