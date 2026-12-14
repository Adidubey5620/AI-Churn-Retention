"""Phase 5 Step 5.3 tests — Stripe Connect OAuth (/api/connect/*)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import jwt
import pytest
import stripe
from sqlalchemy.sql.elements import BinaryExpression, BooleanClauseList

from app.config import settings
from app.database import get_db
from app.main import app
from app.models.founder import FounderUser
from app.models.tenant import Tenant
from app.services.connect import (
    ConnectOAuthError,
    create_connect_state_token,
    verify_connect_state_token,
)

TEST_SESSION_SECRET = "phase5-connect-test-session-secret-32bytes"
TEST_ISSUER = "https://clerk.churnrescue.test"
TEST_AZP = "https://app.churnrescue.test"
TEST_FRONTEND_URL = "https://app.churnrescue.test"
TEST_CLIENT_ID = "ca_test_connect_12345"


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


def _sign_clerk_jwt(sub: str = "user_connect_owner_1") -> str:
    now = datetime.now(tz=timezone.utc)
    return jwt.encode(
        {
            "sub": sub,
            "email": "founder@acme.io",
            "iss": TEST_ISSUER,
            "azp": TEST_AZP,
            "iat": int(now.timestamp()),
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
        if op_name == "ne":
            return left_val != right_val
    return True


class _ConnectFakeDb:
    """In-memory AsyncSession honoring == and != predicates on Tenant and FounderUser."""

    def __init__(
        self,
        *,
        tenants: list[Tenant] | None = None,
        founders: list[FounderUser] | None = None,
    ) -> None:
        self.tenants = list(tenants or [])
        self.founders = list(founders or [])
        self.commits = 0
        self.rollbacks = 0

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
        self.rollbacks += 1


def _make_founder_and_tenant(
    *,
    clerk_user_id: str = "user_connect_owner_1",
    stripe_account_id: str | None = None,
    stripe_connect_status: str = "NOT_CONNECTED",
) -> tuple[FounderUser, Tenant]:
    tenant_id = uuid.uuid4()
    tenant = Tenant(
        id=tenant_id,
        company_name="Acme Connect Co",
        api_key_hash="bcrypt_hash",
        api_key_prefix="cr_live_connect",
        allowed_origins=["https://app.acme.io"],
        stripe_account_id=stripe_account_id,
        stripe_connect_status=stripe_connect_status,
    )
    founder = FounderUser(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        clerk_user_id=clerk_user_id,
        email="founder@acme.io",
        role="OWNER",
    )
    return founder, tenant


@pytest.fixture(autouse=True)
def _configure_env(monkeypatch: pytest.MonkeyPatch):
    app.dependency_overrides.clear()
    monkeypatch.setattr(settings, "SESSION_SECRET", TEST_SESSION_SECRET)
    monkeypatch.setattr(settings, "CLERK_JWT_KEY", PUBLIC_KEY_PEM)
    monkeypatch.setattr(settings, "CLERK_JWKS_URL", "")
    monkeypatch.setattr(settings, "CLERK_ISSUER", TEST_ISSUER)
    monkeypatch.setattr(settings, "CLERK_AUTHORIZED_PARTIES", TEST_AZP)
    monkeypatch.setattr(settings, "STRIPE_CONNECT_CLIENT_ID", TEST_CLIENT_ID)
    monkeypatch.setattr(settings, "STRIPE_CONNECT_REDIRECT_URI", "")
    monkeypatch.setattr(settings, "FRONTEND_APP_URL", TEST_FRONTEND_URL)
    yield
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 1. Auth, Provisioning & Client ID Configuration Guards on /api/connect/start
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_connect_start_guards_auth_provisioning_and_client_id(
    monkeypatch: pytest.MonkeyPatch,
):
    founder, tenant = _make_founder_and_tenant()
    app.dependency_overrides[get_db] = lambda: _ConnectFakeDb(
        tenants=[tenant], founders=[founder]
    )

    unprovisioned_token = _sign_clerk_jwt(sub="user_unprovisioned_connect")
    provisioned_token = _sign_clerk_jwt(sub=founder.clerk_user_id)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get("/api/connect/start")).status_code == 401
        assert (
            await client.get(
                "/api/connect/start",
                headers={"Authorization": f"Bearer {unprovisioned_token}"},
            )
        ).status_code == 403

        monkeypatch.setattr(settings, "STRIPE_CONNECT_CLIENT_ID", "")
        r_503 = await client.get(
            "/api/connect/start",
            headers={"Authorization": f"Bearer {provisioned_token}"},
        )
        assert r_503.status_code == 503


# ---------------------------------------------------------------------------
# 2. /api/connect/start Generates Valid Authorize URL & Signed State
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_connect_start_returns_valid_stripe_authorize_url_and_state(
    monkeypatch: pytest.MonkeyPatch,
):
    founder, tenant = _make_founder_and_tenant()
    app.dependency_overrides[get_db] = lambda: _ConnectFakeDb(
        tenants=[tenant], founders=[founder]
    )
    token = _sign_clerk_jwt(sub=founder.clerk_user_id)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://api.churnrescue.test"
    ) as client:
        resp = await client.get(
            "/api/connect/start",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["expires_in_seconds"] == 600

    parsed = urlsplit(body["authorize_url"])
    assert parsed.scheme == "https"
    assert parsed.netloc == "connect.stripe.com"
    assert parsed.path == "/oauth/authorize"
    qs = parse_qs(parsed.query)
    assert qs["response_type"] == ["code"]
    assert qs["client_id"] == [TEST_CLIENT_ID]
    assert qs["scope"] == ["read_write"]
    assert qs["redirect_uri"] == ["https://api.churnrescue.test/api/connect/callback"]

    decoded_tenant_id, decoded_founder_id = verify_connect_state_token(qs["state"][0])
    assert decoded_tenant_id == tenant.id
    assert decoded_founder_id == founder.id

    # Explicit STRIPE_CONNECT_REDIRECT_URI override is honored
    monkeypatch.setattr(
        settings,
        "STRIPE_CONNECT_REDIRECT_URI",
        "https://custom-api.example.com/api/connect/callback",
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://api.churnrescue.test"
    ) as client:
        resp_override = await client.get(
            "/api/connect/start",
            headers={"Authorization": f"Bearer {token}"},
        )
    qs_override = parse_qs(urlsplit(resp_override.json()["authorize_url"]).query)
    assert qs_override["redirect_uri"] == [
        "https://custom-api.example.com/api/connect/callback"
    ]


# ---------------------------------------------------------------------------
# 3. /api/connect/callback Happy Path & Idempotent Re-Link
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_connect_callback_links_stripe_account_and_redirects():
    founder, tenant = _make_founder_and_tenant()
    fake_db = _ConnectFakeDb(tenants=[tenant], founders=[founder])
    app.dependency_overrides[get_db] = lambda: fake_db

    state = create_connect_state_token(tenant.id, founder.id)

    with patch(
        "app.api.connect.exchange_oauth_code",
        AsyncMock(return_value="acct_connected_123"),
    ) as mock_exchange:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/api/connect/callback",
                params={"code": "ac_test_oauth_code", "state": state},
                follow_redirects=False,
            )

    assert resp.status_code == 302
    assert (
        resp.headers["location"]
        == f"{TEST_FRONTEND_URL}/dashboard/billing?connect=success"
    )
    mock_exchange.assert_awaited_once_with("ac_test_oauth_code")
    assert tenant.stripe_account_id == "acct_connected_123"
    assert tenant.stripe_connect_status == "CONNECTED"
    assert fake_db.commits == 1

    # Re-linking the exact same account to the same tenant succeeds without conflict
    with patch(
        "app.api.connect.exchange_oauth_code",
        AsyncMock(return_value="acct_connected_123"),
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp_relink = await client.get(
                "/api/connect/callback",
                params={"code": "ac_test_relink", "state": state},
                follow_redirects=False,
            )
    assert resp_relink.status_code == 302
    assert (
        resp_relink.headers["location"]
        == f"{TEST_FRONTEND_URL}/dashboard/billing?connect=success"
    )


# ---------------------------------------------------------------------------
# 4. /api/connect/callback Error Paths (access_denied, invalid_state, exchange_failed)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_connect_callback_error_paths_redirect_safely_without_mutation():
    founder, tenant = _make_founder_and_tenant()
    fake_db = _ConnectFakeDb(tenants=[tenant], founders=[founder])
    app.dependency_overrides[get_db] = lambda: fake_db

    now = datetime.now(tz=timezone.utc)
    expired_state = jwt.encode(
        {
            "tenant_id": str(tenant.id),
            "founder_id": str(founder.id),
            "purpose": "stripe_connect_oauth",
            "exp": int((now - timedelta(minutes=5)).timestamp()),
        },
        TEST_SESSION_SECRET,
        algorithm="HS256",
    )
    wrong_purpose_state = jwt.encode(
        {
            "tenant_id": str(tenant.id),
            "founder_id": str(founder.id),
            "purpose": "different_purpose",
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        TEST_SESSION_SECRET,
        algorithm="HS256",
    )
    valid_state = create_connect_state_token(tenant.id, founder.id)

    with patch(
        "app.api.connect.exchange_oauth_code",
        AsyncMock(side_effect=ConnectOAuthError("Invalid grant")),
    ) as mock_exchange:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            r_denied = await client.get(
                "/api/connect/callback",
                params={
                    "error": "access_denied",
                    "error_description": "User cancelled flow",
                },
                follow_redirects=False,
            )
            r_missing = await client.get(
                "/api/connect/callback",
                params={"state": valid_state},
                follow_redirects=False,
            )
            r_expired = await client.get(
                "/api/connect/callback",
                params={"code": "ac_1", "state": expired_state},
                follow_redirects=False,
            )
            r_wrong_purpose = await client.get(
                "/api/connect/callback",
                params={"code": "ac_1", "state": wrong_purpose_state},
                follow_redirects=False,
            )
            r_tampered = await client.get(
                "/api/connect/callback",
                params={"code": "ac_1", "state": "tampered.jwt.value"},
                follow_redirects=False,
            )
            r_exchange_fail = await client.get(
                "/api/connect/callback",
                params={"code": "ac_bad", "state": valid_state},
                follow_redirects=False,
            )

    assert r_denied.status_code == 302
    assert (
        r_denied.headers["location"]
        == f"{TEST_FRONTEND_URL}/dashboard/billing?connect=error&reason=access_denied"
    )
    for r_bad_state in (r_missing, r_expired, r_wrong_purpose, r_tampered):
        assert r_bad_state.status_code == 302
        assert (
            r_bad_state.headers["location"]
            == f"{TEST_FRONTEND_URL}/dashboard/billing?connect=error&reason=invalid_state"
        )

    assert r_exchange_fail.status_code == 302
    assert (
        r_exchange_fail.headers["location"]
        == f"{TEST_FRONTEND_URL}/dashboard/billing?connect=error&reason=exchange_failed"
    )
    # exchange_oauth_code only ran on r_exchange_fail (never on access_denied/bad states)
    mock_exchange.assert_awaited_once_with("ac_bad")
    assert tenant.stripe_account_id is None
    assert tenant.stripe_connect_status == "NOT_CONNECTED"


# ---------------------------------------------------------------------------
# 5. /api/connect/callback Duplicate Account Conflict Across Tenants
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_connect_callback_duplicate_account_redirects_with_conflict():
    founder_a, tenant_a = _make_founder_and_tenant(
        clerk_user_id="user_tenant_a",
        stripe_account_id="acct_connected_123",
        stripe_connect_status="CONNECTED",
    )
    founder_b, tenant_b = _make_founder_and_tenant(
        clerk_user_id="user_tenant_b",
        stripe_account_id=None,
        stripe_connect_status="NOT_CONNECTED",
    )
    fake_db = _ConnectFakeDb(
        tenants=[tenant_a, tenant_b],
        founders=[founder_a, founder_b],
    )
    app.dependency_overrides[get_db] = lambda: fake_db

    state_b = create_connect_state_token(tenant_b.id, founder_b.id)
    with patch(
        "app.api.connect.exchange_oauth_code",
        AsyncMock(return_value="acct_connected_123"),
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/api/connect/callback",
                params={"code": "ac_dup", "state": state_b},
                follow_redirects=False,
            )

    assert resp.status_code == 302
    assert (
        resp.headers["location"]
        == f"{TEST_FRONTEND_URL}/dashboard/billing?connect=error&reason=account_already_linked"
    )
    assert tenant_a.stripe_account_id == "acct_connected_123"
    assert tenant_a.stripe_connect_status == "CONNECTED"
    assert tenant_b.stripe_account_id is None
    assert tenant_b.stripe_connect_status == "NOT_CONNECTED"


# ---------------------------------------------------------------------------
# 6. POST /api/connect/disconnect & Best-Effort Deauthorize Tolerance
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_connect_disconnect_clears_account_even_if_deauthorize_fails():
    founder, tenant = _make_founder_and_tenant(
        stripe_account_id="acct_connected_123",
        stripe_connect_status="CONNECTED",
    )
    fake_db = _ConnectFakeDb(tenants=[tenant], founders=[founder])
    app.dependency_overrides[get_db] = lambda: fake_db
    token = _sign_clerk_jwt(sub=founder.clerk_user_id)

    with patch(
        "app.services.connect.stripe.OAuth.deauthorize",
        side_effect=stripe.APIError(message="Already deauthorized"),
    ) as mock_deauth:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/connect/disconnect",
                headers={"Authorization": f"Bearer {token}"},
            )

    assert resp.status_code == 200
    assert resp.json() == {
        "stripe_connect_status": "DISCONNECTED",
        "stripe_account_id": None,
    }
    mock_deauth.assert_called_once_with(
        api_key=settings.STRIPE_SECRET_KEY,
        client_id=TEST_CLIENT_ID,
        stripe_user_id="acct_connected_123",
    )
    assert tenant.stripe_account_id is None
    assert tenant.stripe_connect_status == "DISCONNECTED"
    assert fake_db.commits == 1
