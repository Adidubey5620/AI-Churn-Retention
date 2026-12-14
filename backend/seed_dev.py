"""Development seed script — inserts a test tenant with a known API key.

Run with:
    py -3 seed_dev.py

The test API key will be: churn-rescue-dev-key-12345
"""

from __future__ import annotations

import asyncio
import os
import sys
from decimal import Decimal

# Allow running from the backend/ directory
sys.path.insert(0, os.path.dirname(__file__))

from dotenv import load_dotenv
load_dotenv(".env")

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

from app.config import settings
from app.models.tenant import Tenant
from app.schemas.policy import TenantOfferPolicy
from app.utils.security import generate_tenant_signing_secret, hash_api_key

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

    lite_price_id = os.getenv("DEV_LITE_PRICE_ID") or "price_dev_lite_placeholder"
    lite_plan_name = "Lite Plan"
    lite_plan_price_usd = Decimal("29.00")
    onboarding_url = "https://cal.com/acme-analytics/onboarding"
    max_trial_extension_days = 21
    offer_policy = TenantOfferPolicy().model_dump(mode="json")
    api_key_prefix = TEST_API_KEY[:12]

    async with session_factory() as db:
        # Check if already seeded
        from sqlalchemy import select
        result = await db.execute(select(Tenant).where(Tenant.company_name == TEST_COMPANY))
        existing = result.scalar_one_or_none()

        if existing:
            existing.api_key_prefix = api_key_prefix
            existing.allowed_origins = TEST_ORIGINS
            existing.lite_price_id = lite_price_id
            existing.lite_plan_name = lite_plan_name
            existing.lite_plan_price_usd = lite_plan_price_usd
            existing.onboarding_url = onboarding_url
            existing.max_trial_extension_days = max_trial_extension_days
            existing.offer_policy = offer_policy
            existing.require_signed_customer_tokens = False
            if not existing.signing_secret_encrypted:
                _, sig_prefix, sig_encrypted = generate_tenant_signing_secret()
                existing.signing_secret_prefix = sig_prefix
                existing.signing_secret_encrypted = sig_encrypted
            await db.commit()
            await db.refresh(existing)
            print(f"[seed] Test tenant already exists: {existing.id}")
            print(f"[seed] api_key_prefix: {existing.api_key_prefix}")
            print(f"[seed] signing_secret_prefix: {existing.signing_secret_prefix}")
            print(f"[seed] require_signed_customer_tokens: {existing.require_signed_customer_tokens}")
            print(f"[seed] Updated allowed_origins: {existing.allowed_origins}")
            print(f"[seed] lite_price_id: {existing.lite_price_id}")
            print(f"[seed] lite_plan_name: {existing.lite_plan_name}")
            print(f"[seed] lite_plan_price_usd: {existing.lite_plan_price_usd}")
            print(f"[seed] onboarding_url: {existing.onboarding_url}")
            print(f"[seed] max_trial_extension_days: {existing.max_trial_extension_days}")
            print(f"[seed] offer_policy: {existing.offer_policy}")
            print(f"[seed] API key (plaintext): {TEST_API_KEY}")
        else:
            _, sig_prefix, sig_encrypted = generate_tenant_signing_secret()
            tenant = Tenant(
                company_name=TEST_COMPANY,
                api_key_hash=hash_api_key(TEST_API_KEY),
                api_key_prefix=api_key_prefix,
                signing_secret_encrypted=sig_encrypted,
                signing_secret_prefix=sig_prefix,
                require_signed_customer_tokens=False,
                allowed_origins=TEST_ORIGINS,
                stripe_connect=False,
                lite_price_id=lite_price_id,
                lite_plan_name=lite_plan_name,
                lite_plan_price_usd=lite_plan_price_usd,
                onboarding_url=onboarding_url,
                max_trial_extension_days=max_trial_extension_days,
                offer_policy=offer_policy,
            )
            db.add(tenant)
            await db.commit()
            await db.refresh(tenant)
            print(f"[seed] Created test tenant: {tenant.id}")
            print(f"[seed] lite_price_id: {tenant.lite_price_id}")
            print(f"[seed] signing_secret_prefix: {tenant.signing_secret_prefix}")
            print(f"[seed] require_signed_customer_tokens: {tenant.require_signed_customer_tokens}")
            print(f"[seed] API key (plaintext): {TEST_API_KEY}")
            print(f"[seed] Use this header: X-Api-Key: {TEST_API_KEY}")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())
