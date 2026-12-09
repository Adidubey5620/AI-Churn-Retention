"""Phase 3 tests — Dynamic tenant CORS/Origin enforcement (403) & /expire endpoint."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.database import get_db
from app.main import app
from app.models.tenant import Tenant
from app.utils.security import hash_api_key

TEST_RAW_KEY = "test-phase3-key-12345"


class _FakeListResult:
    def __init__(self, items: list[object]) -> None:
        self._items = items

    def scalars(self) -> _FakeListResult:
        return self

    def all(self) -> list[object]:
        return self._items


class _FakeScalarResult:
    def __init__(self, item: object | None) -> None:
        self._item = item

    def scalar_one_or_none(self) -> object | None:
        return self._item


class _FakeDb:
    def __init__(self, tenants: list[Tenant], session_obj: object | None = None) -> None:
        self._tenants = tenants
        self._session_obj = session_obj
        self.added: list[object] = []
        self.commits = 0

    async def execute(self, stmt: object) -> object:
        sql = str(stmt)
        if "FROM tenants" in sql:
            return _FakeListResult(list(self._tenants))
        return _FakeScalarResult(self._session_obj)

    def add(self, obj: object) -> None:
        if getattr(obj, "id", None) is None:
            setattr(obj, "id", uuid.uuid4())
        self.added.append(obj)

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        self.commits += 1

    async def refresh(self, _obj: object) -> None:
        pass


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_origin_allowed_returns_201_and_disallowed_returns_403():
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Acme Corp",
        api_key_hash=hash_api_key(TEST_RAW_KEY),
        allowed_origins=[
            "http://localhost:3000",
            "http://127.0.0.1:5500",
        ],
    )
    fake_db = _FakeDb([tenant])
    app.dependency_overrides[get_db] = lambda: fake_db

    payload = {
        "stripe_customer_id": "cus_testOrigin1234",
        "subscription_tier": "team",
        "last_active_date": "2026-12-01",
        "monthly_spend_usd": 149.0,
    }

    with patch(
        "app.api.session.call_gemini",
        AsyncMock(return_value=("How can we help?", False, None, {})),
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # 1. Allowed origin -> 201 Created
            r_ok = await client.post(
                "/api/session/start",
                headers={
                    "X-Api-Key": TEST_RAW_KEY,
                    "Origin": "http://localhost:3000",
                },
                json=payload,
            )
            assert r_ok.status_code == 201
            assert r_ok.headers.get("access-control-allow-origin") == "http://localhost:3000"

            # 2. Disallowed origin -> 403 Forbidden
            r_forbidden = await client.post(
                "/api/session/start",
                headers={
                    "X-Api-Key": TEST_RAW_KEY,
                    "Origin": "http://evil-site.test",
                },
                json=payload,
            )
            assert r_forbidden.status_code == 403

            # 3. Missing Origin (non-browser curl) -> 201 Created
            r_no_origin = await client.post(
                "/api/session/start",
                headers={"X-Api-Key": TEST_RAW_KEY},
                json=payload,
            )
            assert r_no_origin.status_code == 201


@pytest.mark.asyncio
async def test_expire_session_marks_active_and_preserves_completed():
    tenant = Tenant(
        id=uuid.uuid4(),
        company_name="Acme Corp",
        api_key_hash=hash_api_key(TEST_RAW_KEY),
        allowed_origins=["http://localhost:3000"],
    )
    now = datetime.now(tz=timezone.utc)

    active_session = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        status="ACTIVE",
        expires_at=now + timedelta(minutes=15),
    )
    app.dependency_overrides[get_db] = lambda: _FakeDb([tenant], active_session)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_exp = await client.post(
            f"/api/session/{active_session.id}/expire",
            headers={
                "X-Api-Key": TEST_RAW_KEY,
                "Origin": "http://localhost:3000",
            },
        )
    assert r_exp.status_code == 200
    assert r_exp.json() == {
        "session_id": str(active_session.id),
        "session_status": "EXPIRED",
    }
    assert active_session.status == "EXPIRED"

    completed_session = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        status="COMPLETED",
        expires_at=now + timedelta(minutes=15),
    )
    app.dependency_overrides[get_db] = lambda: _FakeDb([tenant], completed_session)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_comp = await client.post(
            f"/api/session/{completed_session.id}/expire",
            headers={
                "X-Api-Key": TEST_RAW_KEY,
                "Origin": "http://localhost:3000",
            },
        )
    assert r_comp.status_code == 200
    assert r_comp.json()["session_status"] == "COMPLETED"
    assert completed_session.status == "COMPLETED"
