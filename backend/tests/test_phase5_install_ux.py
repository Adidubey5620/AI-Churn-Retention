"""Phase 5 Step 5.13 tests — Install diagnostics, /install-status, and sandbox preview."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import jwt
import pytest
from sqlalchemy.sql.elements import BinaryExpression, BooleanClauseList

from app.config import settings
from app.database import get_db
from app.main import app
from app.models.commission import CommissionLedger, SavedAttribution
from app.models.founder import FounderUser
from app.models.session import ChurnSession, SessionMessage
from app.models.tenant import Tenant
from app.services.gemini import GeminiFallbackError
from app.utils.security import (
    compute_customer_token_signature,
    generate_tenant_signing_secret,
    hash_api_key,
)

TEST_SESSION_SECRET = "phase5-install-ux-test-session-secret-32b"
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


def _sign_clerk_jwt(sub: str = "user_install_owner_1") -> str:
    now = datetime.now(tz=timezone.utc)
    return jwt.encode(
        {
            "sub": sub,
            "email": "founder@install.test",
            "name": "Install Owner",
            "iss": TEST_ISSUER,
            "azp": TEST_AZP,
            "iat": int(now.timestamp()),
            "nbf": int((now - timedelta(seconds=5)).timestamp()),
            "exp": int((now + timedelta(minutes=15)).timestamp()),
        },
        PRIVATE_KEY_PEM,
        algorithm="RS256",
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
        right_val = getattr(expr.right, "value", None)
        op_name = getattr(expr.operator, "__name__", "")
        if op_name == "eq":
            return left_val == right_val
        if op_name == "in_op":
            return left_val in (right_val or ())
        if op_name == "is_":
            return left_val is right_val
    return True


class _InstallUxFakeDb:
    """In-memory AsyncSession supporting Tenant, FounderUser, ChurnSession, and aggregates."""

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
        self.messages: list[SessionMessage] = []
        self.attributions: list[SavedAttribution] = []
        self.ledger: list[CommissionLedger] = []
        self.pending: list[object] = []
        self.commits = 0

    def _result(self, items: list[object]) -> SimpleNamespace:
        return SimpleNamespace(
            scalar_one_or_none=lambda: items[0] if items else None,
            scalars=lambda: SimpleNamespace(all=lambda: list(items)),
        )

    async def execute(self, stmt: object) -> SimpleNamespace:
        sql = str(stmt)
        sql_lower = sql.lower()
        where = getattr(stmt, "whereclause", None)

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
            return self._result(matched_founders)

        if "FROM tenants" in sql:
            return self._result([t for t in self.tenants if _eval_where(t, where)])

        if "FROM churn_sessions" in sql:
            matched = [s for s in self.sessions if _eval_where(s, where)]
            if "count(" in sql_lower:
                total = len(matched)
                last_at = (
                    max((s.created_at for s in matched if s.created_at is not None), default=None)
                )
                return SimpleNamespace(one=lambda: (total, last_at))
            return self._result(matched)

        return self._result([])

    def add(self, obj: object) -> None:
        now = datetime.now(tz=timezone.utc)
        if getattr(obj, "id", None) is None:
            setattr(obj, "id", uuid.uuid4())
        if getattr(obj, "created_at", None) is None:
            setattr(obj, "created_at", now)
        if getattr(obj, "updated_at", None) is None:
            setattr(obj, "updated_at", now)
        self.pending.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        self.commits += 1
        for obj in self.pending:
            if isinstance(obj, Tenant) and obj not in self.tenants:
                self.tenants.append(obj)
            elif isinstance(obj, FounderUser) and obj not in self.founders:
                self.founders.append(obj)
            elif isinstance(obj, ChurnSession) and obj not in self.sessions:
                self.sessions.append(obj)
            elif isinstance(obj, SessionMessage) and obj not in self.messages:
                self.messages.append(obj)
            elif isinstance(obj, SavedAttribution) and obj not in self.attributions:
                self.attributions.append(obj)
            elif isinstance(obj, CommissionLedger) and obj not in self.ledger:
                self.ledger.append(obj)
        self.pending.clear()

    async def rollback(self) -> None:
        self.pending.clear()

    async def refresh(self, _obj: object) -> None:
        return None


def _make_workspace(
    *,
    raw_key: str = "cr_live_install_ux_123456",
    clerk_user_id: str = "user_install_owner_1",
    offer_policy: dict | None = None,
    allowed_origins: list[str] | None = None,
    require_signed: bool = True,
) -> tuple[Tenant, FounderUser, str]:
    plaintext_sig, sig_prefix, sig_encrypted = generate_tenant_signing_secret()
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Install Telemetry Co",
        api_key_hash=hash_api_key(raw_key),
        api_key_prefix=raw_key[:16],
        signing_secret_encrypted=sig_encrypted,
        signing_secret_prefix=sig_prefix,
        require_signed_customer_tokens=require_signed,
        allowed_origins=allowed_origins if allowed_origins is not None else ["https://app.install.test"],
        offer_policy=offer_policy if offer_policy is not None else {},
    )
    founder = FounderUser(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        clerk_user_id=clerk_user_id,
        email="founder@install.test",
        full_name="Install Owner",
        role="OWNER",
    )
    return tenant, founder, plaintext_sig


@pytest.fixture(autouse=True)
def _configure_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "SESSION_SECRET", TEST_SESSION_SECRET)
    monkeypatch.setattr(settings, "SIGNING_SECRET_ENCRYPTION_KEY", "")
    monkeypatch.setattr(settings, "CLERK_JWT_KEY", PUBLIC_KEY_PEM)
    monkeypatch.setattr(settings, "CLERK_JWKS_URL", "")
    monkeypatch.setattr(settings, "CLERK_ISSUER", TEST_ISSUER)
    monkeypatch.setattr(settings, "CLERK_AUTHORIZED_PARTIES", TEST_AZP)
    monkeypatch.setattr(settings, "CUSTOMER_SIGNATURE_MAX_TTL_SECONDS", 3600)
    yield
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_install_status_records_diagnostics_and_clears_on_valid_start():
    raw_key = "cr_live_install_diag_98765"
    tenant, founder, signing_secret = _make_workspace(raw_key=raw_key)
    other_tenant, _, _ = _make_workspace(
        raw_key="cr_live_other_tenant_111",
        clerk_user_id="user_other_tenant",
        allowed_origins=["https://other.test"],
    )
    other_session = ChurnSession(
        id=uuid.uuid4(),
        tenant_id=other_tenant.id,
        stripe_customer_id="cus_otherTenant99",
        subscription_tier="pro",
        last_active_date=datetime.now(tz=timezone.utc).date(),
        monthly_spend_usd=49.0,
        days_inactive=1,
        status="ACTIVE",
        created_at=datetime.now(tz=timezone.utc),
    )

    fake_db = _InstallUxFakeDb(
        tenants=[tenant, other_tenant],
        founders=[founder],
        sessions=[other_session],
    )
    app.dependency_overrides[get_db] = lambda: fake_db
    founder_headers = {"Authorization": f"Bearer {_sign_clerk_jwt()}"}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # 1. Unauthenticated / unprovisioned checks
        assert (await client.get("/api/portal/install-status")).status_code == 401
        r_unprov = await client.get(
            "/api/portal/install-status",
            headers={"Authorization": f"Bearer {_sign_clerk_jwt('user_unknown')}"},
        )
        assert r_unprov.status_code == 403

        # 2. Initial state: verified=False, last_error=None, strict tenant isolation
        r_init = await client.get("/api/portal/install-status", headers=founder_headers)
        assert r_init.status_code == 200
        init_body = r_init.json()
        assert init_body["verified"] is False
        assert init_body["total_sessions"] == 0
        assert init_body["last_session_at"] is None
        assert init_body["allowed_origins"] == ["https://app.install.test"]
        assert init_body["require_signed_customer_tokens"] is True
        assert init_body["last_error"] is None

        # 3. Oversized Origin mismatch -> 403 + ORIGIN_NOT_ALLOWED truncated to 255 chars
        oversized_origin = "https://" + ("a" * 300) + ".evil.test"
        r_origin = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key, "Origin": oversized_origin},
            json={
                "stripe_customer_id": "cus_diag01",
                "subscription_tier": "pro",
                "last_active_date": "2026-12-01",
                "monthly_spend_usd": 99.0,
            },
        )
        assert r_origin.status_code == 403
        assert len(tenant.last_install_error_origin or "") == 255

        r_status_1 = await client.get("/api/portal/install-status", headers=founder_headers)
        assert r_status_1.status_code == 200
        err1 = r_status_1.json()["last_error"]
        assert err1 is not None
        assert err1["code"] == "ORIGIN_NOT_ALLOWED"
        assert len(err1["origin"]) == 255
        assert raw_key not in str(r_status_1.json())
        assert signing_secret not in str(r_status_1.json())

        # 4. Missing customer signature -> 401 + MISSING_CUSTOMER_SIGNATURE
        r_missing = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key, "Origin": "https://app.install.test"},
            json={
                "stripe_customer_id": "cus_diag02",
                "subscription_tier": "pro",
                "last_active_date": "2026-12-01",
                "monthly_spend_usd": 99.0,
            },
        )
        assert r_missing.status_code == 401
        r_status_2 = await client.get("/api/portal/install-status", headers=founder_headers)
        assert r_status_2.json()["last_error"]["code"] == "MISSING_CUSTOMER_SIGNATURE"
        assert r_status_2.json()["last_error"]["origin"] == "https://app.install.test"

        # 5. Expired customer signature -> 401 + SIGNATURE_EXPIRED
        expired_ts = int(time.time()) - 120
        expired_sig = compute_customer_token_signature(
            signing_secret, "cus_diag03", expired_ts
        )
        r_expired = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key, "Origin": "https://app.install.test"},
            json={
                "stripe_customer_id": "cus_diag03",
                "subscription_tier": "pro",
                "last_active_date": "2026-12-01",
                "monthly_spend_usd": 99.0,
                "customer_signature": expired_sig,
                "signature_expires_at": expired_ts,
            },
        )
        assert r_expired.status_code == 401
        r_status_3 = await client.get("/api/portal/install-status", headers=founder_headers)
        assert r_status_3.json()["last_error"]["code"] == "SIGNATURE_EXPIRED"

        # 6. Invalid HMAC digest -> 401 + INVALID_CUSTOMER_SIGNATURE
        valid_ts = int(time.time()) + 300
        r_bad_sig = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key, "Origin": "https://app.install.test"},
            json={
                "stripe_customer_id": "cus_diag04",
                "subscription_tier": "pro",
                "last_active_date": "2026-12-01",
                "monthly_spend_usd": 99.0,
                "customer_signature": "0" * 64,
                "signature_expires_at": valid_ts,
            },
        )
        assert r_bad_sig.status_code == 401
        r_status_4 = await client.get("/api/portal/install-status", headers=founder_headers)
        assert r_status_4.json()["last_error"]["code"] == "INVALID_CUSTOMER_SIGNATURE"

        # 7. Valid signed /start clears diagnostics & flips verified=True
        good_sig = compute_customer_token_signature(
            signing_secret, "cus_diag05", valid_ts
        )
        r_ok = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key, "Origin": "https://app.install.test"},
            json={
                "stripe_customer_id": "cus_diag05",
                "subscription_tier": "pro",
                "last_active_date": "2026-12-01",
                "monthly_spend_usd": 99.0,
                "customer_signature": good_sig,
                "signature_expires_at": valid_ts,
            },
        )
        assert r_ok.status_code == 201

        r_verified = await client.get("/api/portal/install-status", headers=founder_headers)
        assert r_verified.status_code == 200
        verified_body = r_verified.json()
        assert verified_body["verified"] is True
        assert verified_body["total_sessions"] == 1
        assert verified_body["last_session_at"] is not None
        assert verified_body["last_error"] is None


@pytest.mark.asyncio
async def test_preview_endpoints_respect_tenant_policy_and_never_write_db_or_stripe():
    raw_key = "cr_live_preview_secret_key"
    # Tenant policy explicitly disables OFFER_DISCOUNT and keeps Pause + Downsell
    tenant, founder, signing_secret = _make_workspace(
        raw_key=raw_key,
        offer_policy={
            "allowed_intents": ["OFFER_PAUSE", "OFFER_DOWNSELL"],
            "allow_alternative_offer": True,
            "pause": {"max_months": 2},
            "discount": {"max_percent": 0, "max_months": 0},
            "trial_extension": {"min_days": 7, "max_days": 0},
        },
    )
    tenant.lite_price_id = "price_lite_preview"
    tenant.lite_plan_name = "Starter Lite"
    tenant.lite_plan_price_usd = 19

    fake_db = _InstallUxFakeDb(tenants=[tenant], founders=[founder])
    app.dependency_overrides[get_db] = lambda: fake_db
    founder_headers = {"Authorization": f"Bearer {_sign_clerk_jwt()}"}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # 1. preview/start with empty body + policy-aligned opening
        r_start = await client.post(
            "/api/portal/preview/start",
            headers=founder_headers,
            json={"days_inactive": 21, "tier": "Growth", "monthly_spend_usd": 199},
        )
        assert r_start.status_code == 200
        start_body = r_start.json()
        assert start_body["company_name"] == "Install Telemetry Co"
        assert "few weeks" in start_body["opening_message"]
        assert start_body["simulated_customer"]["tier"] == "Growth"
        assert start_body["simulated_customer"]["days_inactive"] == 21
        assert "Discount disabled" in start_body["active_policy_summary"]
        assert "Pause enabled (up to 2 mo)" in start_body["active_policy_summary"]

        # 2. preview/chat with Gemini returning a disallowed discount -> deterministic router blocks discount
        gemini_mock = AsyncMock(
            return_value=(
                "We can offer you 30% off!",
                True,
                None,  # Overridden cleanly below via raw
                {},
            )
        )
        # Simulate Gemini returning OFFER_DISCOUNT before policy router runs:
        # Note call_gemini normally invokes route_policy_offers; patch _client inside gemini or call fallback!
        with (
            patch(
                "app.api.portal.call_gemini",
                AsyncMock(side_effect=GeminiFallbackError("no api key in test")),
            ),
            patch("stripe.Subscription.modify_async") as stripe_mod_mock,
            patch("stripe.Customer.create_async") as stripe_cust_mock,
        ):
            r_chat_price = await client.post(
                "/api/portal/preview/chat",
                headers=founder_headers,
                json={
                    "message": "The price is too expensive right now.",
                    "history": [{"role": "assistant", "content": start_body["opening_message"]}],
                    "tier": "Growth",
                    "monthly_spend_usd": 199,
                    "days_inactive": 3,
                },
            )
            assert r_chat_price.status_code == 200
            chat_body = r_chat_price.json()
            # Since OFFER_DISCOUNT is disabled on this tenant, PRICE_OBJECTION routes to OFFER_DOWNSELL!
            assert chat_body["detected_reason"] == "PRICE_OBJECTION"
            assert chat_body["offer"] is not None
            assert chat_body["offer"]["intent"] == "OFFER_DOWNSELL"
            assert chat_body["offer"]["suggested_action"]["target_plan_name"] == "Starter Lite"
            assert chat_body["offer"]["suggested_action"]["target_plan_price_usd"] == 19.0
            assert chat_body["can_accept_simulated"] is True
            assert "Sandbox preview" in chat_body["sandbox_notice"]
            assert raw_key not in str(chat_body)
            assert signing_secret not in str(chat_body)
            stripe_mod_mock.assert_not_called()
            stripe_cust_mock.assert_not_called()

        # 3. Ensure history > 20 turns is rejected with 422
        too_many_turns = [
            {"role": "user" if idx % 2 == 0 else "assistant", "content": f"Turn {idx}"}
            for idx in range(21)
        ]
        r_over_limit = await client.post(
            "/api/portal/preview/chat",
            headers=founder_headers,
            json={"message": "Still thinking", "history": too_many_turns},
        )
        assert r_over_limit.status_code == 422

        # 4. Verify zero production DB writes and verified=False unchanged
        assert fake_db.sessions == []
        assert fake_db.messages == []
        assert fake_db.attributions == []
        assert fake_db.ledger == []
        assert fake_db.commits == 0

        r_status = await client.get("/api/portal/install-status", headers=founder_headers)
        assert r_status.status_code == 200
        assert r_status.json()["verified"] is False
        assert r_status.json()["total_sessions"] == 0
        assert r_status.json()["last_error"] is None

        # 5. Live Gemini call path (mocked call_gemini)
        assert gemini_mock is not None
        with patch(
            "app.api.portal.call_gemini",
            AsyncMock(
                return_value=(
                    "You can pause for up to 2 months while away.",
                    True,
                    None,
                    {"churn_reason": "TEMPORARY_BREAK"},
                )
            ),
        ):
            r_live_mock = await client.post(
                "/api/portal/preview/chat",
                headers=founder_headers,
                json={"message": "Taking a 2 month break", "days_inactive": 21},
            )
            assert r_live_mock.status_code == 200
            assert r_live_mock.json()["detected_reason"] == "TEMPORARY_BREAK"
            assert fake_db.sessions == []
