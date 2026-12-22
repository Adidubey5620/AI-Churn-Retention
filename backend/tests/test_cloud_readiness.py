"""Cloud deployment readiness tests — zero-DB /health, CORS normalization, sandbox guard."""

from __future__ import annotations

from types import SimpleNamespace
import uuid

from fastapi import HTTPException
import httpx
import pytest

from app.api.session import resolve_tenant_stripe_account
from app.config import Settings, settings
from app.database import get_db
from app.main import app
from app.models.tenant import Tenant
from app.utils.security import hash_api_key


@pytest.fixture(autouse=True)
def _cleanup():
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_health_get_and_head_never_touch_database():
    db_called = False

    async def _fail_if_db_touched():
        nonlocal db_called
        db_called = True
        raise AssertionError("/health MUST NOT query or resolve the database")

    app.dependency_overrides[get_db] = _fail_if_db_touched

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for path in ("/health", "/api/health"):
            r_get = await client.get(path)
            assert r_get.status_code == 200
            assert r_get.json() == {"status": "ok"}

            r_head = await client.head(path)
            assert r_head.status_code == 200

    assert db_called is False


@pytest.mark.asyncio
async def test_health_ready_queries_db_and_returns_503_on_failure():
    executed_queries: list[str] = []

    class _OkDb:
        async def execute(self, stmt: object) -> SimpleNamespace:
            executed_queries.append(str(stmt))
            return SimpleNamespace()

    class _BrokenDb:
        async def execute(self, _stmt: object) -> SimpleNamespace:
            raise RuntimeError("Neon connection timeout")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        app.dependency_overrides[get_db] = lambda: _OkDb()
        r_ok = await client.get("/health/ready")
        assert r_ok.status_code == 200
        assert r_ok.json() == {"status": "ok"}
        assert any("SELECT 1" in q for q in executed_queries)

        app.dependency_overrides[get_db] = lambda: _BrokenDb()
        r_err = await client.get("/health/ready")
        assert r_err.status_code == 503


def test_parsed_cors_origins_normalizes_frontend_url_and_cors_origins():
    cfg = Settings(
        DATABASE_URL="postgresql+asyncpg://u:p@localhost/db",
        GEMINI_API_KEY="gem-key",
        STRIPE_SECRET_KEY="sk_test_123",
        SESSION_SECRET="session-secret",
        FRONTEND_APP_URL="https://Churn-Rescue.vercel.app/",
        CORS_ORIGINS="https://custom.domain.com/ , https://churn-rescue.vercel.app",
        CORS_ALLOWED_ORIGINS="http://localhost:3000/",
    )
    assert cfg.parsed_cors_origins == [
        "https://churn-rescue.vercel.app",
        "https://custom.domain.com",
        "http://localhost:3000",
    ]


def test_allow_stripe_sandbox_in_production_respects_test_key_and_fails_closed_for_live(
    monkeypatch: pytest.MonkeyPatch,
):
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Sandbox Demo",
        api_key_hash=hash_api_key("cr_live_demo_cloud"),
        api_key_prefix="cr_live_demo",
        allowed_origins=["https://demo.vercel.app"],
        stripe_account_id=None,
        stripe_connect_status="NOT_CONNECTED",
    )

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "ALLOW_STRIPE_SANDBOX_IN_PRODUCTION", False)
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "sk_test_sandbox_123")
    with pytest.raises(HTTPException) as exc_default:
        resolve_tenant_stripe_account(tenant)
    assert exc_default.value.status_code == 403

    monkeypatch.setattr(settings, "ALLOW_STRIPE_SANDBOX_IN_PRODUCTION", True)
    assert resolve_tenant_stripe_account(tenant) is None

    # Even with the flag enabled, sk_live_ keys MUST still fail closed
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "sk_live_prod_123")
    with pytest.raises(HTTPException) as exc_live:
        resolve_tenant_stripe_account(tenant)
    assert exc_live.value.status_code == 403
