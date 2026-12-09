"""Development seed script — inserts a test tenant with a known API key.

Run with:
    py -3 seed_dev.py

The test API key will be: churn-rescue-dev-key-12345
"""

from __future__ import annotations

import asyncio
import os
import sys

# Allow running from the backend/ directory
sys.path.insert(0, os.path.dirname(__file__))

from dotenv import load_dotenv
load_dotenv(".env")

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

from app.config import settings
from app.models.tenant import Tenant
from app.utils.security import hash_api_key

TEST_API_KEY = "churn-rescue-dev-key-12345"
TEST_COMPANY = "Acme Corp (Dev)"
TEST_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5500",
    "http://127.0.0.1:5500",
]


async def seed() -> None:
    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as db:
        # Check if already seeded
        from sqlalchemy import select
        result = await db.execute(select(Tenant).where(Tenant.company_name == TEST_COMPANY))
        existing = result.scalar_one_or_none()

        if existing:
            existing.allowed_origins = TEST_ORIGINS
            await db.commit()
            print(f"[seed] Test tenant already exists: {existing.id}")
            print(f"[seed] Updated allowed_origins: {TEST_ORIGINS}")
            print(f"[seed] API key (plaintext): {TEST_API_KEY}")
        else:
            tenant = Tenant(
                company_name=TEST_COMPANY,
                api_key_hash=hash_api_key(TEST_API_KEY),
                allowed_origins=TEST_ORIGINS,
                stripe_connect=False,
            )
            db.add(tenant)
            await db.commit()
            await db.refresh(tenant)
            print(f"[seed] Created test tenant: {tenant.id}")
            print(f"[seed] API key (plaintext): {TEST_API_KEY}")
            print(f"[seed] Use this header: X-Api-Key: {TEST_API_KEY}")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())
