"""Phase 5 Step 5.2 tests — Clerk RS256 JWT verification, /api/auth/me, and /api/auth/workspace."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
import httpx
import jwt
import pytest
from sqlalchemy import DateTime
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql.elements import BinaryExpression, BooleanClauseList

from app.config import settings
from app.database import Base, get_db
import app.models as _models  # noqa: F401 - register all ORM models on Base.metadata
from app.main import app
from app.models.founder import FounderUser
from app.models.tenant import Tenant
from app.schemas.policy import TenantOfferPolicy
from app.utils.clerk_auth import ClerkClaims, get_current_founder
from app.utils.security import verify_api_key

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
WRONG_PRIVATE_KEY_PEM, _ = _generate_rsa_pem_pair()


def _sign_rs256(
    *,
    sub: str = "user_clerk_001",
    email: str | None = "founder@acme.io",
    name: str | None = "Ada Lovelace",
    iss: str | None = TEST_ISSUER,
    azp: str | None = TEST_AZP,
    exp_delta: timedelta = timedelta(minutes=15),
    private_pem: str = PRIVATE_KEY_PEM,
) -> str:
    now = datetime.now(tz=timezone.utc)
    payload: dict[str, object] = {
        "sub": sub,
        "iat": int(now.timestamp()),
        "nbf": int((now - timedelta(seconds=5)).timestamp()),
        "exp": int((now + exp_delta).timestamp()),
    }
    if email is not None:
        payload["email"] = email
    if name is not None:
        payload["name"] = name
    if iss is not None:
        payload["iss"] = iss
    if azp is not None:
        payload["azp"] = azp
    return jwt.encode(payload, private_pem, algorithm="RS256", headers={"kid": "kid_test_1"})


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


class _AuthFakeDb:
    """In-memory AsyncSession modeling Tenant + FounderUser unique constraints."""

    def __init__(
        self,
        *,
        tenants: list[Tenant] | None = None,
        founders: list[FounderUser] | None = None,
        raise_integrity_on_commit: bool = False,
    ) -> None:
        self.tenants = list(tenants or [])
        self.founders = list(founders or [])
        self.pending: list[object] = []
        self.raise_integrity_on_commit = raise_integrity_on_commit
        self.rollbacks = 0

    def _scalar_result(self, items: list[object]) -> SimpleNamespace:
        return SimpleNamespace(
            scalar_one_or_none=lambda: items[0] if items else None,
            scalars=lambda: SimpleNamespace(all=lambda: list(items)),
        )

    async def execute(self, stmt: object) -> SimpleNamespace:
        sql = str(stmt)
        where = getattr(stmt, "whereclause", None)
        if "FROM founder_users" in sql:
            founder_pool = self.founders + [o for o in self.pending if isinstance(o, FounderUser)]
            matched_founders = [f for f in founder_pool if _eval_where(f, where)]
            if "JOIN tenants" in sql:
                tenant_pool = self.tenants + [o for o in self.pending if isinstance(o, Tenant)]
                pairs = [
                    (f, t)
                    for f in matched_founders
                    for t in tenant_pool
                    if t.id == f.tenant_id
                ]
                return SimpleNamespace(first=lambda: pairs[0] if pairs else None)
            return self._scalar_result(matched_founders)
        if "FROM tenants" in sql:
            pool = self.tenants + [o for o in self.pending if isinstance(o, Tenant)]
            return self._scalar_result([t for t in pool if _eval_where(t, where)])
        return self._scalar_result([])

    def add(self, obj: object) -> None:
        if getattr(obj, "id", None) is None:
            setattr(obj, "id", uuid.uuid4())
        now = datetime.now(tz=timezone.utc)
        if getattr(obj, "created_at", None) is None:
            setattr(obj, "created_at", now)
        if getattr(obj, "updated_at", None) is None:
            setattr(obj, "updated_at", now)
        if isinstance(obj, Tenant):
            if getattr(obj, "stripe_connect_status", None) is None:
                obj.stripe_connect_status = "NOT_CONNECTED"
            if getattr(obj, "billing_status", None) is None:
                obj.billing_status = "INACTIVE"
        if isinstance(obj, FounderUser) and getattr(obj, "role", None) is None:
            obj.role = "OWNER"
        self.pending.append(obj)

    async def flush(self) -> None:
        for obj in self.pending:
            if getattr(obj, "id", None) is None:
                setattr(obj, "id", uuid.uuid4())

    async def commit(self) -> None:
        if self.raise_integrity_on_commit:
            self.raise_integrity_on_commit = False
            raise IntegrityError("duplicate clerk_user_id", None, Exception("unique"))
        for obj in self.pending:
            if isinstance(obj, Tenant) and obj not in self.tenants:
                self.tenants.append(obj)
            elif isinstance(obj, FounderUser):
                if any(f.clerk_user_id == obj.clerk_user_id for f in self.founders):
                    raise IntegrityError("duplicate clerk_user_id", None, Exception("unique"))
                self.founders.append(obj)
        self.pending.clear()

    async def rollback(self) -> None:
        self.rollbacks += 1
        self.pending.clear()

    async def refresh(self, _obj: object) -> None:
        return None


@pytest.fixture(autouse=True)
def _configure_clerk_settings(monkeypatch: pytest.MonkeyPatch):
    app.dependency_overrides.clear()
    monkeypatch.setattr(settings, "CLERK_JWT_KEY", PUBLIC_KEY_PEM)
    monkeypatch.setattr(settings, "CLERK_JWKS_URL", "")
    monkeypatch.setattr(settings, "CLERK_ISSUER", TEST_ISSUER)
    monkeypatch.setattr(settings, "CLERK_AUTHORIZED_PARTIES", TEST_AZP)
    yield
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 1 & 2. Missing/Malformed Headers + Invalid/Expired/Forged Tokens -> 401
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_auth_rejects_missing_malformed_expired_wrong_key_and_forged_tokens():
    app.dependency_overrides[get_db] = lambda: _AuthFakeDb()

    expired_token = _sign_rs256(exp_delta=timedelta(minutes=-5))
    wrong_key_token = _sign_rs256(private_pem=WRONG_PRIVATE_KEY_PEM)
    wrong_issuer_token = _sign_rs256(iss="https://evil.issuer.test")
    wrong_azp_token = _sign_rs256(azp="https://evil.origin.test")
    forged_hs256_token = jwt.encode(
        {
            "sub": "user_attacker",
            "iss": TEST_ISSUER,
            "azp": TEST_AZP,
            "exp": int((datetime.now(tz=timezone.utc) + timedelta(minutes=10)).timestamp()),
        },
        "forged-hmac-secret-at-least-32-bytes-long",
        algorithm="HS256",
    )
    forged_none_token = jwt.encode(
        {
            "sub": "user_attacker",
            "iss": TEST_ISSUER,
            "azp": TEST_AZP,
            "exp": int((datetime.now(tz=timezone.utc) + timedelta(minutes=10)).timestamp()),
        },
        None,
        algorithm="none",
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get("/api/auth/me")).status_code == 401
        assert (
            await client.get("/api/auth/me", headers={"Authorization": "Basic abc"})
        ).status_code == 401
        assert (
            await client.get("/api/auth/me", headers={"Authorization": "Bearer   "})
        ).status_code == 401

        for bad_tok in (
            expired_token,
            wrong_key_token,
            wrong_issuer_token,
            wrong_azp_token,
            forged_hs256_token,
            forged_none_token,
            "not.a.jwt",
        ):
            resp = await client.get(
                "/api/auth/me",
                headers={"Authorization": f"Bearer {bad_tok}"},
            )
            assert resp.status_code == 401


# ---------------------------------------------------------------------------
# 3. Unconfigured Clerk Settings -> 503 Service Unavailable
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_auth_returns_503_when_clerk_unconfigured(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "CLERK_JWT_KEY", "")
    monkeypatch.setattr(settings, "CLERK_JWKS_URL", "")
    app.dependency_overrides[get_db] = lambda: _AuthFakeDb()

    token = _sign_rs256()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
        )

    assert resp.status_code == 503


# ---------------------------------------------------------------------------
# 4. GET /api/auth/me Pre-Onboarding + Escaped PEM Newlines
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_auth_me_unprovisioned_returns_false_and_handles_escaped_pem(
    monkeypatch: pytest.MonkeyPatch,
):
    escaped_pem = PUBLIC_KEY_PEM.replace("\n", "\\n")
    monkeypatch.setattr(settings, "CLERK_JWT_KEY", escaped_pem)
    app.dependency_overrides[get_db] = lambda: _AuthFakeDb()

    token = _sign_rs256(sub="user_new_001")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
        )

    assert resp.status_code == 200
    assert resp.json() == {
        "provisioned": False,
        "clerk_user_id": "user_new_001",
        "founder": None,
        "tenant": None,
    }


# ---------------------------------------------------------------------------
# 5, 6 & 7. Workspace Creation, One-Time Key Verification, 409 Conflict & /me
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_workspace_atomic_provisioning_duplicate_409_and_auth_me():
    fake_db = _AuthFakeDb()
    app.dependency_overrides[get_db] = lambda: fake_db

    token = _sign_rs256(
        sub="user_clerk_owner_1",
        email="Founder@Acme.io",
        name="Ada Lovelace",
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        create_resp = await client.post(
            "/api/auth/workspace",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "company_name": "  Acme SaaS Inc  ",
                "email": "Founder@Acme.io",
                "full_name": "Ada Lovelace",
                "allowed_origin": "https://app.acme.io/",
            },
        )

    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["provisioned"] is True
    assert created["founder"]["clerk_user_id"] == "user_clerk_owner_1"
    assert created["founder"]["email"] == "founder@acme.io"
    assert created["founder"]["role"] == "OWNER"
    assert created["tenant"]["company_name"] == "Acme SaaS Inc"
    assert created["tenant"]["allowed_origins"] == ["https://app.acme.io"]
    assert created["tenant"]["stripe_connect_status"] == "NOT_CONNECTED"
    assert created["tenant"]["billing_status"] == "INACTIVE"

    plaintext_key = created["api_key"]
    assert plaintext_key.startswith("cr_live_")
    assert created["tenant"]["api_key_prefix"] == plaintext_key[:16]

    assert len(fake_db.tenants) == 1
    assert len(fake_db.founders) == 1
    stored_tenant = fake_db.tenants[0]
    assert verify_api_key(plaintext_key, stored_tenant.api_key_hash) is True
    assert TenantOfferPolicy.from_tenant(stored_tenant) == TenantOfferPolicy()

    # Duplicate workspace creation returns 409 Conflict
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        dup_resp = await client.post(
            "/api/auth/workspace",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "company_name": "Acme SaaS Inc",
                "email": "founder@acme.io",
            },
        )
    assert dup_resp.status_code == 409

    # Race-condition IntegrityError during commit also returns 409 + rollback
    race_db = _AuthFakeDb(raise_integrity_on_commit=True)
    app.dependency_overrides[get_db] = lambda: race_db
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        race_resp = await client.post(
            "/api/auth/workspace",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "company_name": "Race Co",
                "email": "race@acme.io",
            },
        )
    assert race_resp.status_code == 409
    assert race_db.rollbacks == 1

    # GET /api/auth/me after provisioning returns founder + tenant without api_key/hash
    app.dependency_overrides[get_db] = lambda: fake_db
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        me_resp = await client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
        )

    assert me_resp.status_code == 200
    me_body = me_resp.json()
    assert me_body["provisioned"] is True
    assert me_body["founder"]["email"] == "founder@acme.io"
    assert me_body["tenant"]["company_name"] == "Acme SaaS Inc"
    assert me_body["tenant"]["api_key_prefix"] == plaintext_key[:16]
    assert "api_key" not in me_body
    assert "api_key" not in me_body["tenant"]
    assert "api_key_hash" not in me_body["tenant"]


# ---------------------------------------------------------------------------
# 8. get_current_founder Dependency (403 Unprovisioned vs Provisioned Tuple)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_current_founder_dependency_403_and_resolved():
    fake_db = _AuthFakeDb()

    with pytest.raises(HTTPException) as exc_info:
        await get_current_founder(
            claims=ClerkClaims(clerk_user_id="user_missing_1"),
            db=fake_db,  # type: ignore[arg-type]
        )
    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "Workspace not provisioned"

    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Provisioned Co",
        api_key_hash="hash",
        api_key_prefix="cr_live_12345678",
        allowed_origins=[],
    )
    founder = FounderUser(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        clerk_user_id="user_provisioned_1",
        email="owner@provisioned.io",
        role="OWNER",
    )
    fake_db_ok = _AuthFakeDb(tenants=[tenant], founders=[founder])

    resolved_founder, resolved_tenant = await get_current_founder(
        claims=ClerkClaims(clerk_user_id="user_provisioned_1"),
        db=fake_db_ok,  # type: ignore[arg-type]
    )
    assert resolved_founder.id == founder.id
    assert resolved_tenant.id == tenant.id


# ---------------------------------------------------------------------------
# 9. Hardened PEM Normalization & PyJWT Key/JWKS Error Handling
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_clerk_auth_handles_malformed_key_single_line_pem_and_jwks_errors(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    app.dependency_overrides[get_db] = lambda: _AuthFakeDb()
    token = _sign_rs256(sub="user_pem_test")

    # 1. Malformed CLERK_JWT_KEY -> 503 (never unhandled 500) without logging key
    bad_key = "not-a-valid-pem-key-secret-value"
    monkeypatch.setattr(settings, "CLERK_JWT_KEY", bad_key)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_bad_key = await client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
    assert r_bad_key.status_code == 503
    captured = capsys.readouterr()
    assert bad_key not in captured.out
    assert bad_key not in captured.err

    # 2. Single-line space-separated and quoted PEM normalizes & verifies cleanly -> 200
    single_line_quoted_pem = f'"{PUBLIC_KEY_PEM.replace(chr(10), " ")}"'
    monkeypatch.setattr(settings, "CLERK_JWT_KEY", single_line_quoted_pem)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_single_line = await client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
    assert r_single_line.status_code == 200
    assert r_single_line.json()["clerk_user_id"] == "user_pem_test"

    # 3. JWKS PyJWKClientConnectionError -> 503, PyJWKClientError -> 401
    monkeypatch.setattr(settings, "CLERK_JWT_KEY", "")
    monkeypatch.setattr(settings, "CLERK_JWKS_URL", "https://clerk.example.test/.well-known/jwks.json")

    class _ConnErrClient:
        def get_signing_key_from_jwt(self, _tok: str) -> object:
            raise jwt.PyJWKClientConnectionError("network timeout")

    class _KeyErrClient:
        def get_signing_key_from_jwt(self, _tok: str) -> object:
            raise jwt.PyJWKClientError("kid not found")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        with patch("app.utils.clerk_auth._get_jwk_client", return_value=_ConnErrClient()):
            r_conn = await client.get(
                "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
            )
            assert r_conn.status_code == 503

        with patch("app.utils.clerk_auth._get_jwk_client", return_value=_KeyErrClient()):
            r_key = await client.get(
                "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
            )
            assert r_key.status_code == 401


def test_all_orm_datetime_columns_are_timezone_aware() -> None:
    """Guard against naive TIMESTAMP WITHOUT TIME ZONE columns that break asyncpg."""
    datetime_cols: list[str] = []
    naive_cols: list[str] = []

    for table_name, table in Base.metadata.tables.items():
        for col in table.columns:
            if isinstance(col.type, DateTime):
                qualified = f"{table_name}.{col.name}"
                datetime_cols.append(qualified)
                if col.type.timezone is not True:
                    naive_cols.append(qualified)

    assert len(datetime_cols) >= 1
    assert naive_cols == [], f"Naive DateTime columns found: {naive_cols}"
