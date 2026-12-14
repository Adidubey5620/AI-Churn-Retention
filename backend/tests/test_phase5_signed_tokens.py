"""Phase 5 Step 5.6c tests — HMAC-signed customer embed tokens & Fernet secret management."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import time
from types import SimpleNamespace
import uuid

from cryptography.fernet import Fernet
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
from app.models.session import ChurnSession
from app.models.tenant import Tenant
from app.utils.security import (
    compute_customer_token_signature,
    decrypt_signing_secret,
    encrypt_signing_secret,
    generate_tenant_signing_secret,
    hash_api_key,
    verify_customer_token_signature,
)

TEST_SESSION_SECRET = "phase5-signed-tokens-test-session-secret-32b"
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


def _sign_clerk_jwt(sub: str = "user_sig_owner_1") -> str:
    now = datetime.now(tz=timezone.utc)
    return jwt.encode(
        {
            "sub": sub,
            "email": "founder@sig.test",
            "name": "Sig Owner",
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


class _SignedTokensFakeDb:
    """In-memory AsyncSession modeling Tenant, FounderUser, and ChurnSession."""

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
        self.pending: list[object] = []

    def _result(self, items: list[object]) -> SimpleNamespace:
        return SimpleNamespace(
            scalar_one_or_none=lambda: items[0] if items else None,
            scalars=lambda: SimpleNamespace(all=lambda: list(items)),
        )

    async def execute(self, stmt: object) -> SimpleNamespace:
        sql = str(stmt)
        where = getattr(stmt, "whereclause", None)

        if "FROM founder_users" in sql:
            founder_pool = self.founders + [
                o for o in self.pending if isinstance(o, FounderUser)
            ]
            matched_founders = [f for f in founder_pool if _eval_where(f, where)]
            if "JOIN tenants" in sql:
                tenant_pool = self.tenants + [
                    o for o in self.pending if isinstance(o, Tenant)
                ]
                pairs = [
                    (f, t)
                    for f in matched_founders
                    for t in tenant_pool
                    if t.id == f.tenant_id
                ]
                return SimpleNamespace(first=lambda: pairs[0] if pairs else None)
            return self._result(matched_founders)

        if "FROM tenants" in sql:
            tenant_pool = self.tenants + [
                o for o in self.pending if isinstance(o, Tenant)
            ]
            return self._result([t for t in tenant_pool if _eval_where(t, where)])

        if "FROM churn_sessions" in sql:
            return self._result([s for s in self.sessions if _eval_where(s, where)])

        return self._result([])

    def add(self, obj: object) -> None:
        now = datetime.now(tz=timezone.utc)
        if getattr(obj, "id", None) is None:
            setattr(obj, "id", uuid.uuid4())
        if getattr(obj, "created_at", None) is None:
            setattr(obj, "created_at", now)
        if getattr(obj, "updated_at", None) is None:
            setattr(obj, "updated_at", now)
        if isinstance(obj, Tenant):
            if getattr(obj, "stripe_connect_status", None) is None:
                obj.stripe_connect_status = "NOT_CONNECTED"
            if getattr(obj, "billing_status", None) is None:
                obj.billing_status = "INACTIVE"
            if getattr(obj, "require_signed_customer_tokens", None) is None:
                obj.require_signed_customer_tokens = True
        if isinstance(obj, FounderUser) and getattr(obj, "role", None) is None:
            obj.role = "OWNER"
        self.pending.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        for obj in self.pending:
            if isinstance(obj, Tenant) and obj not in self.tenants:
                self.tenants.append(obj)
            elif isinstance(obj, FounderUser) and obj not in self.founders:
                self.founders.append(obj)
            elif isinstance(obj, ChurnSession) and obj not in self.sessions:
                self.sessions.append(obj)
        self.pending.clear()

    async def rollback(self) -> None:
        self.pending.clear()

    async def refresh(self, _obj: object) -> None:
        return None


def _make_signed_tenant(
    *,
    raw_key: str = "cr_live_sigtest_123456789",
    require_signed: bool = True,
    with_secret: bool = True,
) -> tuple[Tenant, str | None]:
    now = datetime.now(tz=timezone.utc)
    plaintext_sig: str | None = None
    sig_prefix: str | None = None
    sig_encrypted: str | None = None
    if with_secret:
        plaintext_sig, sig_prefix, sig_encrypted = generate_tenant_signing_secret()

    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Signed Co",
        api_key_hash=hash_api_key(raw_key),
        api_key_prefix=raw_key[:16],
        signing_secret_encrypted=sig_encrypted,
        signing_secret_prefix=sig_prefix,
        require_signed_customer_tokens=require_signed,
        allowed_origins=["https://app.signed.test"],
        stripe_account_id="acct_signed_1",
        stripe_connect_status="CONNECTED",
        billing_status="ACTIVE",
        created_at=now,
        updated_at=now,
    )
    return tenant, plaintext_sig


def _base_start_payload(customer_id: str = "cus_SignedCust01") -> dict[str, object]:
    return {
        "stripe_customer_id": customer_id,
        "subscription_tier": "pro",
        "last_active_date": "2026-12-10",
        "monthly_spend_usd": 99.0,
    }


@pytest.fixture(autouse=True)
def _cleanup(monkeypatch: pytest.MonkeyPatch):
    app.dependency_overrides.clear()
    if hasattr(app.state, "limiter"):
        app.state.limiter.reset()
    monkeypatch.setattr(settings, "SESSION_SECRET", TEST_SESSION_SECRET)
    monkeypatch.setattr(settings, "SIGNING_SECRET_ENCRYPTION_KEY", "")
    monkeypatch.setattr(settings, "CUSTOMER_SIGNATURE_MAX_TTL_SECONDS", 3600)
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "CLERK_JWT_KEY", PUBLIC_KEY_PEM)
    monkeypatch.setattr(settings, "CLERK_JWKS_URL", "")
    monkeypatch.setattr(settings, "CLERK_ISSUER", TEST_ISSUER)
    monkeypatch.setattr(settings, "CLERK_AUTHORIZED_PARTIES", TEST_AZP)
    yield
    if hasattr(app.state, "limiter"):
        app.state.limiter.reset()
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 1. Fernet encrypt/decrypt round-trip & HMAC-SHA256 helper verification
# ---------------------------------------------------------------------------
def test_fernet_roundtrip_and_hmac_signature_helpers(monkeypatch: pytest.MonkeyPatch):
    secret = "cr_sig_test_plaintext_secret_12345"
    # Default SESSION_SECRET-derived Fernet key
    ct_default = encrypt_signing_secret(secret)
    assert ct_default != secret
    assert decrypt_signing_secret(ct_default) == secret

    # Dedicated SIGNING_SECRET_ENCRYPTION_KEY Fernet key
    explicit_fernet_key = Fernet.generate_key().decode("utf-8")
    monkeypatch.setattr(settings, "SIGNING_SECRET_ENCRYPTION_KEY", explicit_fernet_key)
    ct_explicit = encrypt_signing_secret(secret)
    assert decrypt_signing_secret(ct_explicit) == secret

    # HMAC verification rules
    now_ts = 1_765_000_000
    sig = compute_customer_token_signature(secret, "cus_Helper01", now_ts + 300)
    assert (
        verify_customer_token_signature(
            signing_secret=secret,
            stripe_customer_id="cus_Helper01",
            expires_at=now_ts + 300,
            provided_signature=sig.upper(),
            now_ts=now_ts,
            max_ttl_seconds=3600,
        )
        is True
    )
    assert (
        verify_customer_token_signature(
            signing_secret=secret,
            stripe_customer_id="cus_Helper01",
            expires_at=now_ts - 11,
            provided_signature=compute_customer_token_signature(
                secret, "cus_Helper01", now_ts - 11
            ),
            now_ts=now_ts,
            max_ttl_seconds=3600,
        )
        is False
    )


# ---------------------------------------------------------------------------
# 2 & 3. POST /api/session/start allows valid HMAC and rejects invalid/expired
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_session_start_enforces_valid_hmac_signature_and_rejects_bad_tokens():
    raw_key = "cr_live_sig_start_123456"
    tenant, plaintext_sig = _make_signed_tenant(raw_key=raw_key, require_signed=True)
    assert plaintext_sig is not None
    fake_db = _SignedTokensFakeDb(tenants=[tenant])
    app.dependency_overrides[get_db] = lambda: fake_db

    now_ts = int(time.time())
    valid_exp = now_ts + 600
    valid_sig = compute_customer_token_signature(
        plaintext_sig, "cus_SignedCust01", valid_exp
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Missing signature -> 401
        r_missing = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key},
            json=_base_start_payload("cus_SignedCust01"),
        )
        assert r_missing.status_code == 401

        # Tampered signature -> 401
        r_tampered = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key},
            json={
                **_base_start_payload("cus_SignedCust01"),
                "customer_signature": "0" * 64,
                "signature_expires_at": valid_exp,
            },
        )
        assert r_tampered.status_code == 401

        # Wrong customer ID -> 401
        r_wrong_cus = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key},
            json={
                **_base_start_payload("cus_OtherVictim99"),
                "customer_signature": valid_sig,
                "signature_expires_at": valid_exp,
            },
        )
        assert r_wrong_cus.status_code == 401

        # Expired timestamp -> 401
        expired_ts = now_ts - 60
        expired_sig = compute_customer_token_signature(
            plaintext_sig, "cus_SignedCust01", expired_ts
        )
        r_expired = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key},
            json={
                **_base_start_payload("cus_SignedCust01"),
                "customer_signature": expired_sig,
                "signature_expires_at": expired_ts,
            },
        )
        assert r_expired.status_code == 401

        # Exceeds CUSTOMER_SIGNATURE_MAX_TTL_SECONDS -> 401
        far_ts = now_ts + 7200
        far_sig = compute_customer_token_signature(
            plaintext_sig, "cus_SignedCust01", far_ts
        )
        r_far = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key},
            json={
                **_base_start_payload("cus_SignedCust01"),
                "customer_signature": far_sig,
                "signature_expires_at": far_ts,
            },
        )
        assert r_far.status_code == 401
        assert len(fake_db.sessions) == 0

        # Valid signature -> 201
        r_ok = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key},
            json={
                **_base_start_payload("cus_SignedCust01"),
                "customer_signature": valid_sig,
                "signature_expires_at": valid_exp,
            },
        )
        assert r_ok.status_code == 201
        assert len(fake_db.sessions) == 1


# ---------------------------------------------------------------------------
# 4. Fail-closed production guard when signing_secret_encrypted is missing
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_session_start_fails_closed_in_production_without_signing_secret(
    monkeypatch: pytest.MonkeyPatch,
):
    raw_key = "cr_live_prod_missing_sig"
    tenant, _ = _make_signed_tenant(
        raw_key=raw_key, require_signed=True, with_secret=False
    )
    fake_db = _SignedTokensFakeDb(tenants=[tenant])
    app.dependency_overrides[get_db] = lambda: fake_db

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key},
            json=_base_start_payload("cus_ProdBlocked01"),
        )

    assert resp.status_code == 403
    assert len(fake_db.sessions) == 0


# ---------------------------------------------------------------------------
# 5. require_signed_customer_tokens=False allows unsigned POST /api/session/start
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_session_start_allows_unsigned_when_tenant_disables_enforcement():
    raw_key = "cr_live_unsigned_ok_1234"
    tenant, _ = _make_signed_tenant(
        raw_key=raw_key, require_signed=False, with_secret=True
    )
    fake_db = _SignedTokensFakeDb(tenants=[tenant])
    app.dependency_overrides[get_db] = lambda: fake_db

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key},
            json=_base_start_payload("cus_UnsignedOk01"),
        )

    assert resp.status_code == 201
    assert len(fake_db.sessions) == 1


# ---------------------------------------------------------------------------
# 6. Workspace creation reveals signing_secret once; /me & /portal/tenant hide it
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_workspace_creation_reveals_signing_secret_once_and_never_leaks():
    fake_db = _SignedTokensFakeDb()
    app.dependency_overrides[get_db] = lambda: fake_db
    token = _sign_clerk_jwt(sub="user_sig_create_1")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_ws = await client.post(
            "/api/auth/workspace",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "company_name": "Sig Workspace Co",
                "email": "owner@sig.test",
            },
        )
        assert r_ws.status_code == 201
        ws_body = r_ws.json()
        sig_secret = ws_body["signing_secret"]
        assert sig_secret.startswith("cr_sig_")
        assert ws_body["tenant"]["signing_secret_prefix"] == sig_secret[:16]
        assert ws_body["tenant"]["require_signed_customer_tokens"] is True

        stored_tenant = fake_db.tenants[0]
        assert stored_tenant.signing_secret_encrypted is not None
        assert decrypt_signing_secret(stored_tenant.signing_secret_encrypted) == sig_secret

        r_me = await client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_me.status_code == 200
        me_body = r_me.json()
        assert "signing_secret" not in me_body
        assert "signing_secret" not in me_body["tenant"]
        assert "signing_secret_encrypted" not in me_body["tenant"]
        assert me_body["tenant"]["signing_secret_prefix"] == sig_secret[:16]

        r_portal = await client.get(
            "/api/portal/tenant",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_portal.status_code == 200
        portal_body = r_portal.json()
        assert "signing_secret" not in portal_body
        assert "signing_secret_encrypted" not in portal_body
        assert portal_body["signing_secret_prefix"] == sig_secret[:16]
        assert portal_body["require_signed_customer_tokens"] is True


# ---------------------------------------------------------------------------
# 7 & 8. Signing secret rotation invalidates old signatures + PATCH toggle & 422
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_signing_secret_rotate_and_portal_toggle(
    capsys: pytest.CaptureFixture[str],
):
    raw_key = "cr_live_rotate_sig_12345"
    tenant, old_sig_secret = _make_signed_tenant(raw_key=raw_key, require_signed=True)
    assert old_sig_secret is not None
    founder = FounderUser(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        clerk_user_id="user_sig_rotate_1",
        email="owner@sig.test",
        role="OWNER",
    )
    fake_db = _SignedTokensFakeDb(tenants=[tenant], founders=[founder])
    app.dependency_overrides[get_db] = lambda: fake_db
    token = _sign_clerk_jwt(sub="user_sig_rotate_1")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Unauthenticated / unprovisioned rejected
        assert (await client.post("/api/portal/signing-secret/rotate")).status_code == 401
        unprov_token = _sign_clerk_jwt(sub="user_unprovisioned_sig")
        assert (
            await client.post(
                "/api/portal/signing-secret/rotate",
                headers={"Authorization": f"Bearer {unprov_token}"},
            )
        ).status_code == 403

        # Rotate signing secret
        r_rot = await client.post(
            "/api/portal/signing-secret/rotate",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_rot.status_code == 200
        rot_body = r_rot.json()
        new_sig_secret = rot_body["signing_secret"]
        assert new_sig_secret.startswith("cr_sig_")
        assert new_sig_secret != old_sig_secret
        assert rot_body["signing_secret_prefix"] == new_sig_secret[:16]
        assert tenant.signing_secret_prefix == new_sig_secret[:16]

        # Old signature fails with 401, new signature succeeds with 201
        exp_ts = int(time.time()) + 300
        old_digest = compute_customer_token_signature(
            old_sig_secret, "cus_Rotated01", exp_ts
        )
        new_digest = compute_customer_token_signature(
            new_sig_secret, "cus_Rotated01", exp_ts
        )
        r_old_sig = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key},
            json={
                **_base_start_payload("cus_Rotated01"),
                "customer_signature": old_digest,
                "signature_expires_at": exp_ts,
            },
        )
        assert r_old_sig.status_code == 401

        r_new_sig = await client.post(
            "/api/session/start",
            headers={"X-Api-Key": raw_key},
            json={
                **_base_start_payload("cus_Rotated01"),
                "customer_signature": new_digest,
                "signature_expires_at": exp_ts,
            },
        )
        assert r_new_sig.status_code == 201

        # PATCH require_signed_customer_tokens updates cleanly and rejects explicit null (422)
        r_patch_false = await client.patch(
            "/api/portal/tenant",
            headers={"Authorization": f"Bearer {token}"},
            json={"require_signed_customer_tokens": False},
        )
        assert r_patch_false.status_code == 200
        assert r_patch_false.json()["require_signed_customer_tokens"] is False
        assert tenant.require_signed_customer_tokens is False

        r_patch_null = await client.patch(
            "/api/portal/tenant",
            headers={"Authorization": f"Bearer {token}"},
            json={"require_signed_customer_tokens": None},
        )
        assert r_patch_null.status_code == 422

    # Ensure neither plaintext nor ciphertext signing secrets were logged
    captured = capsys.readouterr()
    assert new_sig_secret not in captured.out
    assert new_sig_secret not in captured.err
    assert (tenant.signing_secret_encrypted or "") not in captured.out
    assert (tenant.signing_secret_encrypted or "") not in captured.err
