"""Idempotent Stripe Test Mode setup helper for Churn-Rescue platform billing.

Creates or reuses:
1. Platform Billing Product ("Churn-Rescue Platform")
2. Monthly Base Licensed Price ($29.00/mo USD -> STRIPE_PLATFORM_PRICE_ID)
3. Stripe Billing Meter ("churn_rescue_commission_cents")
4. Metered Commission Price ($0.01 per cent unit attached to the Billing Meter)

Safety guarantees:
- Aborts immediately unless STRIPE_SECRET_KEY starts with 'sk_test_'.
- Never prints secret values from .env.
- Never modifies .env unless '--write-env' is explicitly passed.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from pathlib import Path
import sys
from typing import Any

from dotenv import dotenv_values
import stripe

PRODUCT_NAME = "Churn-Rescue Platform"
PRODUCT_METADATA = {
    "app": "churn_rescue_platform",
    "managed_by": "setup_stripe_sandbox",
}
BASE_PRICE_LOOKUP_KEY = "churn_rescue_platform_base_29_usd_monthly"
BASE_PRICE_UNIT_AMOUNT_CENTS = 2900
METER_DISPLAY_NAME = "Churn-Rescue Verified Save Commission (Cents)"
METER_EVENT_NAME = "churn_rescue_commission_cents"
METERED_PRICE_LOOKUP_KEY = "churn_rescue_commission_metered_cents_monthly"


def _default_env_path() -> Path:
    return Path(__file__).resolve().parent.parent / ".env"


def _as_dict(obj: Any) -> dict[str, Any]:
    """Convert a StripeObject or Mapping cleanly to a plain Python dict."""
    if obj is None:
        return {}
    if hasattr(obj, "to_dict"):
        return dict(obj.to_dict())
    if isinstance(obj, Mapping):
        return dict(obj)
    return {}


def _validate_test_secret_key(raw_key: str | None) -> str:
    key = (raw_key or "").strip()
    if not key:
        raise RuntimeError(
            "STRIPE_SECRET_KEY is missing or blank in .env. "
            "Set a Stripe Test Mode key (sk_test_...) before running this script."
        )
    if key.startswith("sk_live_"):
        raise RuntimeError(
            "ABORTED: STRIPE_SECRET_KEY starts with 'sk_live_'. "
            "This helper only runs against Stripe Test Mode ('sk_test_...')."
        )
    if not key.startswith("sk_test_"):
        raise RuntimeError(
            "ABORTED: STRIPE_SECRET_KEY must start with 'sk_test_'."
        )
    return key


def _find_or_create_product() -> tuple[Any, bool]:
    products = stripe.Product.list(active=True, limit=100)
    for prod in products.auto_paging_iter():
        prod_dict = _as_dict(prod)
        meta = _as_dict(prod_dict.get("metadata") or getattr(prod, "metadata", None))
        prod_name = prod_dict.get("name") or getattr(prod, "name", "")
        if meta.get("app") == PRODUCT_METADATA["app"] or prod_name == PRODUCT_NAME:
            return prod, False

    created = stripe.Product.create(
        name=PRODUCT_NAME,
        description="Base platform subscription and verified-save commission billing for Churn-Rescue.",
        metadata=PRODUCT_METADATA,
    )
    return created, True


def _find_or_create_base_price(product_id: str) -> tuple[Any, bool]:
    prices = stripe.Price.list(product=product_id, active=True, limit=100)
    for price in prices.auto_paging_iter():
        price_dict = _as_dict(price)
        if price_dict.get("lookup_key") == BASE_PRICE_LOOKUP_KEY:
            return price, False
        recurring = _as_dict(price_dict.get("recurring") or getattr(price, "recurring", None))
        if (
            price_dict.get("unit_amount") == BASE_PRICE_UNIT_AMOUNT_CENTS
            and price_dict.get("currency") == "usd"
            and bool(recurring)
            and recurring.get("interval") == "month"
            and (recurring.get("usage_type") or "licensed") == "licensed"
        ):
            return price, False

    created = stripe.Price.create(
        product=product_id,
        currency="usd",
        unit_amount=BASE_PRICE_UNIT_AMOUNT_CENTS,
        recurring={"interval": "month", "usage_type": "licensed"},
        lookup_key=BASE_PRICE_LOOKUP_KEY,
        nickname="Churn-Rescue Platform Base ($29/mo)",
    )
    return created, True


def _find_or_create_meter() -> tuple[Any, bool]:
    meters = stripe.billing.Meter.list(status="active", limit=100)
    for meter in meters.auto_paging_iter():
        meter_dict = _as_dict(meter)
        if meter_dict.get("event_name") == METER_EVENT_NAME:
            return meter, False

    created = stripe.billing.Meter.create(
        display_name=METER_DISPLAY_NAME,
        event_name=METER_EVENT_NAME,
        default_aggregation={"formula": "sum"},
    )
    return created, True


def _find_or_create_metered_price(product_id: str, meter_id: str) -> tuple[Any, bool]:
    prices = stripe.Price.list(product=product_id, active=True, limit=100)
    for price in prices.auto_paging_iter():
        price_dict = _as_dict(price)
        if price_dict.get("lookup_key") == METERED_PRICE_LOOKUP_KEY:
            return price, False
        recurring = _as_dict(price_dict.get("recurring") or getattr(price, "recurring", None))
        if (
            bool(recurring)
            and recurring.get("usage_type") == "metered"
            and recurring.get("meter") == meter_id
        ):
            return price, False

    created = stripe.Price.create(
        product=product_id,
        currency="usd",
        unit_amount=1,
        recurring={
            "interval": "month",
            "usage_type": "metered",
            "meter": meter_id,
        },
        lookup_key=METERED_PRICE_LOOKUP_KEY,
        nickname="Churn-Rescue Verified Save Commission ($0.01/cent unit)",
    )
    return created, True


def _update_env_file(env_path: Path, updates: dict[str, str]) -> list[str]:
    """Preserve existing .env lines and update/append specified keys safely."""
    existing_text = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
    lines = existing_text.splitlines()
    seen_keys: set[str] = set()
    updated_keys: list[str] = []
    new_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue

        key_part, val_part = line.split("=", 1)
        key = key_part.strip()
        if key in updates:
            seen_keys.add(key)
            current_val = val_part.strip()
            # Keep existing non-empty Connect settings untouched; always sync STRIPE_PLATFORM_PRICE_ID
            if key == "STRIPE_PLATFORM_PRICE_ID" or not current_val:
                new_lines.append(f"{key}={updates[key]}")
                updated_keys.append(key)
            else:
                new_lines.append(line)
        else:
            new_lines.append(line)

    for key, value in updates.items():
        if key not in seen_keys:
            new_lines.append(f"{key}={value}")
            updated_keys.append(key)

    output_text = "\n".join(new_lines).rstrip("\n") + "\n"
    env_path.write_text(output_text, encoding="utf-8")
    return updated_keys


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Idempotently provision Stripe Test Mode platform billing & meter resources."
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=_default_env_path(),
        help="Path to backend .env file (default: backend/.env).",
    )
    parser.add_argument(
        "--write-env",
        action="store_true",
        help="Write STRIPE_PLATFORM_PRICE_ID and STRIPE_CONNECT_REDIRECT_URI into --env-file.",
    )
    args = parser.parse_args()

    env_path: Path = args.env_file.resolve()
    if not env_path.exists():
        print(f"ERROR: Env file not found: {env_path}", file=sys.stderr)
        return 1

    env_values = dotenv_values(env_path)
    try:
        secret_key = _validate_test_secret_key(env_values.get("STRIPE_SECRET_KEY"))
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    stripe.api_key = secret_key

    product, product_created = _find_or_create_product()
    base_price, base_created = _find_or_create_base_price(product.id)
    meter, meter_created = _find_or_create_meter()
    metered_price, metered_created = _find_or_create_metered_price(product.id, meter.id)

    print("Stripe Test Mode resources ready:")
    print(f"  Product:       {product.id} ({'created' if product_created else 'reused'})")
    print(f"  Base Price:    {base_price.id} ($29.00/mo licensed, {'created' if base_created else 'reused'})")
    print(f"  Billing Meter: {meter.id} (event={METER_EVENT_NAME}, {'created' if meter_created else 'reused'})")
    print(f"  Metered Price: {metered_price.id} ($0.01/unit metered, {'created' if metered_created else 'reused'})")
    print()

    if args.write_env:
        written = _update_env_file(
            env_path,
            {
                "STRIPE_PLATFORM_PRICE_ID": base_price.id,
                "STRIPE_CONNECT_REDIRECT_URI": "http://localhost:8000/api/connect/callback",
            },
        )
        print(f"Updated keys in {env_path.name}: {', '.join(written) if written else 'none (already set)'}")
        print()

    print("# Paste into backend/.env:")
    print(f"STRIPE_PLATFORM_PRICE_ID={base_price.id}")
    print("STRIPE_CONNECT_REDIRECT_URI=http://localhost:8000/api/connect/callback")
    print("STRIPE_CONNECT_CLIENT_ID=ca_REPLACE_FROM_STRIPE_DASHBOARD")
    print("STRIPE_CONNECT_WEBHOOK_SECRET=whsec_REPLACE_FROM_STRIPE_CONNECT_WEBHOOK")
    print()
    print("# Optional Billing Meter / Metered Commission Price IDs (for Phase 5+ metered invoicing):")
    print(f"# STRIPE_COMMISSION_METER_ID={meter.id}")
    print(f"# STRIPE_COMMISSION_METER_EVENT_NAME={METER_EVENT_NAME}")
    print(f"# STRIPE_COMMISSION_PRICE_ID={metered_price.id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
