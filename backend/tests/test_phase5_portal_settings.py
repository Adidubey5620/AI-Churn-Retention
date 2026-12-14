"""Phase 5 Step 5.5 tests — Founder Portal tenant settings, offer policy CRUD & API key rotation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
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
from app.models.founder import FounderUser
from app.models.tenant import Tenant
from app.utils.security import hash_api_key, verify_api_key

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


def _sign_rs256(
    *,
    sub: str = "user_portal_a",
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


class _PortalFakeDb:
    """In-memory AsyncSession modeling FounderUser and Tenant."""

    def __init__(
        self,
        *,
        tenants: list[Tenant] | None = None,
        founders: list[FounderUser] | None = None,
    ) -> None:
        self.tenants = list(tenants or [])
        self.founders = list(founders or [])
        self.commits = 0

    def _result(self, items: list[object]) -> SimpleNamespace:
        return SimpleNamespace(
            scalar_one_or_none=lambda: items[0] if items else None,
            scalars=lambda: SimpleNamespace(all=lambda: list(items)),
        )

    async def execute(self, stmt: object) -> SimpleNamespace:
        sql = str(stmt)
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
        return self._result([])

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        return None


def _make_tenant(
    *,
    company_name: str = "Acme SaaS",
    raw_key: str = "cr_live_initialkey123456",
    lite_plan_price_usd: Decimal | None = Decimal("29.50"),
) -> Tenant:
    now = datetime.now(tz=timezone.utc)
    return Tenant(
        id=uuid.uuid4(),
        company_name=company_name,
        api_key_hash=hash_api_key(raw_key),
        api_key_prefix=raw_key[:16],
        allowed_origins=["https://app.acme.io"],
        stripe_connect=True,
        stripe_account_id="acct_portal_01",
        stripe_connect_status="CONNECTED",
        billing_status="ACTIVE",
        lite_price_id="price_1LitePortal",
        lite_plan_name="Lite Tier",
        lite_plan_price_usd=lite_plan_price_usd,
        onboarding_url="https://cal.com/acme/setup",
        max_trial_extension_days=21,
        offer_policy={},
        created_at=now,
        updated_at=now,
    )


def _make_founder(tenant: Tenant, *, clerk_user_id: str = "user_portal_a") -> FounderUser:
    now = datetime.now(tz=timezone.utc)
    return FounderUser(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        clerk_user_id=clerk_user_id,
        email="founder@acme.io",
        full_name="Ada Lovelace",
        role="OWNER",
        created_at=now,
        updated_at=now,
    )


@pytest.fixture(autouse=True)
def _cleanup_and_clerk(monkeypatch: pytest.MonkeyPatch):
    app.dependency_overrides.clear()
    if hasattr(app.state, "limiter"):
        app.state.limiter.reset()
    monkeypatch.setattr(settings, "CLERK_JWT_KEY", PUBLIC_KEY_PEM)
    monkeypatch.setattr(settings, "CLERK_JWKS_URL", "")
    monkeypatch.setattr(settings, "CLERK_ISSUER", TEST_ISSUER)
    monkeypatch.setattr(settings, "CLERK_AUTHORIZED_PARTIES", TEST_AZP)
    yield
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 1. Auth & provisioning guards (401 / 403)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_portal_endpoints_require_auth_and_provisioned_founder():
    fake_db = _PortalFakeDb(tenants=[], founders=[])
    app.dependency_overrides[get_db] = lambda: fake_db
    unprovisioned_token = _sign_rs256(sub="user_unprovisioned")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for method, path in (
            ("GET", "/api/portal/tenant"),
            ("PATCH", "/api/portal/tenant"),
            ("POST", "/api/portal/api-key/rotate"),
        ):
            kwargs = {"json": {"company_name": "Updated"}} if method == "PATCH" else {}

            r_401 = await client.request(method, path, **kwargs)
            assert r_401.status_code == 401

            r_403 = await client.request(
                method,
                path,
                headers={"Authorization": f"Bearer {unprovisioned_token}"},
                **kwargs,
            )
            assert r_403.status_code == 403


# ---------------------------------------------------------------------------
# 2. GET /api/portal/tenant returns strict config with zero key leakage
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_portal_tenant_serializes_decimal_and_hides_api_key_secrets():
    tenant = _make_tenant(lite_plan_price_usd=Decimal("29.50"))
    founder = _make_founder(tenant)
    fake_db = _PortalFakeDb(tenants=[tenant], founders=[founder])
    app.dependency_overrides[get_db] = lambda: fake_db
    token = _sign_rs256(sub=founder.clerk_user_id)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.get(
            "/api/portal/tenant",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == str(tenant.id)
    assert body["company_name"] == "Acme SaaS"
    assert body["api_key_prefix"] == "cr_live_initialk"
    assert "api_key" not in body
    assert "api_key_hash" not in body
    assert body["lite_plan_price_usd"] == 29.5
    assert isinstance(body["lite_plan_price_usd"], float)
    assert body["max_trial_extension_days"] == 21
    assert set(body["offer_policy"]["allowed_intents"]) == {
        "OFFER_PAUSE",
        "OFFER_DISCOUNT",
        "OFFER_DOWNSELL",
        "OFFER_TRIAL_EXTENSION",
    }
    assert body["stripe_account_id"] == "acct_portal_01"
    assert body["stripe_connect_status"] == "CONNECTED"
    assert body["billing_status"] == "ACTIVE"


# ---------------------------------------------------------------------------
# 3. PATCH /api/portal/tenant partial updates, normalization & policy sync
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_patch_portal_tenant_partial_updates_normalization_and_policy_sync():
    tenant = _make_tenant()
    founder = _make_founder(tenant)
    fake_db = _PortalFakeDb(tenants=[tenant], founders=[founder])
    app.dependency_overrides[get_db] = lambda: fake_db
    token = _sign_rs256(sub=founder.clerk_user_id)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # 3a. Update offer_policy only -> preserves company_name, normalizes max_trial_extension_days
        r_policy = await client.patch(
            "/api/portal/tenant",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "offer_policy": {
                    "allowed_intents": ["OFFER_PAUSE", "OFFER_TRIAL_EXTENSION"],
                    "allow_alternative_offer": False,
                    "pause": {"max_months": 2},
                    "discount": {"max_percent": 0, "max_months": 0},
                    "trial_extension": {"min_days": 7, "max_days": 14},
                }
            },
        )
        assert r_policy.status_code == 200
        data_policy = r_policy.json()
        assert data_policy["company_name"] == "Acme SaaS"
        assert data_policy["allowed_origins"] == ["https://app.acme.io"]
        assert data_policy["max_trial_extension_days"] == 14
        assert tenant.max_trial_extension_days == 14
        assert data_policy["offer_policy"]["allow_alternative_offer"] is False
        assert data_policy["offer_policy"]["pause"]["max_months"] == 2

        # 3b. Update allowed_origins (trailing slashes, mixed case, duplicates) + integer USD price
        r_origins = await client.patch(
            "/api/portal/tenant",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "allowed_origins": [
                    "HTTPS://App.Acme.IO/",
                    "http://localhost:3000/",
                    "https://app.acme.io",
                ],
                "lite_plan_price_usd": 29,
                "max_trial_extension_days": 28,
            },
        )
        assert r_origins.status_code == 200
        data_origins = r_origins.json()
        assert data_origins["allowed_origins"] == [
            "https://app.acme.io",
            "http://localhost:3000",
        ]
        assert data_origins["lite_plan_price_usd"] == 29.0
        assert data_origins["max_trial_extension_days"] == 28
        # Synced into persisted offer_policy.trial_extension.max_days
        assert data_origins["offer_policy"]["trial_extension"]["max_days"] == 28
        assert tenant.offer_policy["trial_extension"]["max_days"] == 28


# ---------------------------------------------------------------------------
# 4. Clearing nullable fields & strict 422 rejection on invalid inputs
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_patch_portal_tenant_clears_nullable_fields_and_rejects_invalid_422():
    tenant = _make_tenant()
    founder = _make_founder(tenant)
    fake_db = _PortalFakeDb(tenants=[tenant], founders=[founder])
    app.dependency_overrides[get_db] = lambda: fake_db
    token = _sign_rs256(sub=founder.clerk_user_id)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Clear nullable fields explicitly
        r_clear = await client.patch(
            "/api/portal/tenant",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "lite_price_id": None,
                "lite_plan_name": None,
                "lite_plan_price_usd": None,
                "onboarding_url": None,
            },
        )
        assert r_clear.status_code == 200
        cleared = r_clear.json()
        assert cleared["lite_price_id"] is None
        assert cleared["lite_plan_name"] is None
        assert cleared["lite_plan_price_usd"] is None
        assert cleared["onboarding_url"] is None
        assert cleared["company_name"] == "Acme SaaS"

        invalid_payloads: list[dict[str, object]] = [
            {"allowed_origins": ["*"]},
            {"allowed_origins": ["https://*.acme.io"]},
            {"allowed_origins": ["https://app.acme.io/settings"]},
            {"allowed_origins": ["ftp://app.acme.io"]},
            {"lite_price_id": "prod_invalid123"},
            {"onboarding_url": "javascript:alert(1)"},
            {"lite_plan_price_usd": True},
            {"lite_plan_price_usd": "29.00"},
            {"company_name": None},
            {"allowed_origins": None},
            {"max_trial_extension_days": None},
            {"offer_policy": None},
            {
                "offer_policy": {
                    "discount": {"max_percent": 75, "max_months": 3},
                }
            },
        ]
        for payload in invalid_payloads:
            r_bad = await client.patch(
                "/api/portal/tenant",
                headers={"Authorization": f"Bearer {token}"},
                json=payload,
            )
            assert r_bad.status_code == 422, f"Expected 422 for {payload}, got {r_bad.status_code}"


# ---------------------------------------------------------------------------
# 5. Cross-tenant isolation: Founder A never reads or mutates Tenant B
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_portal_cross_tenant_isolation():
    tenant_a = _make_tenant(company_name="Tenant Alpha")
    tenant_b = _make_tenant(company_name="Tenant Beta")
    founder_a = _make_founder(tenant_a, clerk_user_id="user_alpha")
    founder_b = _make_founder(tenant_b, clerk_user_id="user_beta")
    fake_db = _PortalFakeDb(
        tenants=[tenant_a, tenant_b],
        founders=[founder_a, founder_b],
    )
    app.dependency_overrides[get_db] = lambda: fake_db
    token_a = _sign_rs256(sub="user_alpha")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_get = await client.get(
            "/api/portal/tenant",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert r_get.status_code == 200
        assert r_get.json()["id"] == str(tenant_a.id)
        assert r_get.json()["company_name"] == "Tenant Alpha"

        r_patch = await client.patch(
            "/api/portal/tenant",
            headers={"Authorization": f"Bearer {token_a}"},
            json={"company_name": "Tenant Alpha Renamed"},
        )
        assert r_patch.status_code == 200
        assert tenant_a.company_name == "Tenant Alpha Renamed"
        assert tenant_b.company_name == "Tenant Beta"


# ---------------------------------------------------------------------------
# 6. POST /api/portal/api-key/rotate returns one-time key & invalidates old hash
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_rotate_portal_api_key_invalidates_old_key_and_never_logs_plaintext(
    capsys: pytest.CaptureFixture[str],
):
    old_key = "cr_live_oldsecretkey_123456"
    tenant = _make_tenant(raw_key=old_key)
    founder = _make_founder(tenant)
    fake_db = _PortalFakeDb(tenants=[tenant], founders=[founder])
    app.dependency_overrides[get_db] = lambda: fake_db
    token = _sign_rs256(sub=founder.clerk_user_id)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/portal/api-key/rotate",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert resp.status_code == 200
    body = resp.json()
    new_key = body["api_key"]
    assert new_key.startswith("cr_live_")
    assert new_key != old_key
    assert body["api_key_prefix"] == new_key[:16]
    assert tenant.api_key_prefix == new_key[:16]
    assert verify_api_key(old_key, tenant.api_key_hash) is False
    assert verify_api_key(new_key, tenant.api_key_hash) is True

    # Ensure plaintext secret was never logged
    captured = capsys.readouterr()
    assert new_key not in captured.out
    assert new_key not in captured.err
