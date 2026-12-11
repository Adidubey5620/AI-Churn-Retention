"""Per-tenant retention offer policy schemas (Phase 4A.4)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.intent import ChurnIntent, ChurnReason

if TYPE_CHECKING:
    from app.models.tenant import Tenant

DEFAULT_ALLOWED_INTENTS: tuple[ChurnIntent, ...] = (
    ChurnIntent.OFFER_PAUSE,
    ChurnIntent.OFFER_DISCOUNT,
    ChurnIntent.OFFER_DOWNSELL,
    ChurnIntent.OFFER_TRIAL_EXTENSION,
)


class PausePolicy(BaseModel):
    """Per-tenant pause duration limits."""

    model_config = ConfigDict(strict=True, frozen=True)

    max_months: int = Field(default=3, ge=0, le=3)


class DiscountPolicy(BaseModel):
    """Per-tenant discount percentage and duration limits."""

    model_config = ConfigDict(strict=True, frozen=True)

    max_percent: int = Field(default=30, ge=0, le=50)
    max_months: int = Field(default=3, ge=0, le=6)

    @field_validator("max_percent")
    @classmethod
    def _validate_max_percent(cls, value: int) -> int:
        if value != 0 and not (5 <= value <= 50):
            raise ValueError("discount.max_percent must be 0 or between 5 and 50")
        return value


class TrialExtensionPolicy(BaseModel):
    """Per-tenant trial extension duration limits."""

    model_config = ConfigDict(strict=True, frozen=True)

    min_days: int = Field(default=7, ge=7, le=30)
    max_days: int = Field(default=21, ge=0, le=30)

    @model_validator(mode="after")
    def _validate_day_bounds(self) -> TrialExtensionPolicy:
        if self.max_days != 0 and self.max_days < self.min_days:
            raise ValueError(
                "trial_extension.max_days must be 0 or >= trial_extension.min_days"
            )
        return self


class TenantOfferPolicy(BaseModel):
    """Strict offer allowlist and numeric concession caps for a single tenant."""

    model_config = ConfigDict(strict=True, frozen=True)

    allowed_intents: list[ChurnIntent] = Field(
        default_factory=lambda: list(DEFAULT_ALLOWED_INTENTS)
    )
    allow_alternative_offer: bool = True
    pause: PausePolicy = Field(default_factory=PausePolicy)
    discount: DiscountPolicy = Field(default_factory=DiscountPolicy)
    trial_extension: TrialExtensionPolicy = Field(
        default_factory=TrialExtensionPolicy
    )

    @field_validator("allowed_intents", mode="before")
    @classmethod
    def _coerce_allowed_intents(cls, value: Any) -> list[ChurnIntent]:
        if value is None:
            return list(DEFAULT_ALLOWED_INTENTS)
        if not isinstance(value, (list, tuple, set)):
            raise ValueError("allowed_intents must be a list of ChurnIntent values")
        seen: set[ChurnIntent] = set()
        coerced: list[ChurnIntent] = []
        for item in value:
            intent = item if isinstance(item, ChurnIntent) else ChurnIntent(str(item))
            if intent == ChurnIntent.PROCESS_CANCEL:
                continue
            if intent not in seen:
                seen.add(intent)
                coerced.append(intent)
        return coerced

    @classmethod
    def from_tenant(cls, tenant: Tenant | None) -> TenantOfferPolicy:
        """Parse tenant.offer_policy JSONB cleanly, defaulting {} to V1 behavior."""
        if tenant is None:
            return cls()

        raw_policy = getattr(tenant, "offer_policy", None)
        data: dict[str, Any] = dict(raw_policy) if isinstance(raw_policy, dict) else {}

        raw_tenant_cap = getattr(tenant, "max_trial_extension_days", 21)
        if raw_tenant_cap is None:
            raw_tenant_cap = 21
        tenant_max_trial = max(0, min(int(raw_tenant_cap), 30))

        raw_trial = data.get("trial_extension")
        if isinstance(raw_trial, dict):
            te = dict(raw_trial)
            min_days = int(te.get("min_days", 7))
            raw_max = te.get("max_days", tenant_max_trial)
            capped_max = 0 if int(raw_max) == 0 else min(int(raw_max), tenant_max_trial)
            if capped_max != 0 and capped_max < 7:
                capped_max = 0
            if capped_max != 0 and capped_max < min_days:
                min_days = max(7, capped_max)
            te["min_days"] = min_days
            te["max_days"] = capped_max
            data["trial_extension"] = te
        elif "trial_extension" not in data:
            if tenant_max_trial < 7:
                data["trial_extension"] = {"min_days": 7, "max_days": 0}
            else:
                data["trial_extension"] = {"min_days": 7, "max_days": tenant_max_trial}

        return cls.model_validate(data)

    def effective_allowed_intents(self, has_lite_price: bool) -> set[ChurnIntent]:
        """Return retention intents that are both allowed and feasible for this tenant."""
        effective: set[ChurnIntent] = set()
        for intent in self.allowed_intents:
            if intent == ChurnIntent.OFFER_PAUSE and self.pause.max_months <= 0:
                continue
            if intent == ChurnIntent.OFFER_DISCOUNT and (
                self.discount.max_percent < 5 or self.discount.max_months <= 0
            ):
                continue
            if intent == ChurnIntent.OFFER_DOWNSELL and not has_lite_price:
                continue
            if intent == ChurnIntent.OFFER_TRIAL_EXTENSION and (
                self.trial_extension.max_days <= 0
                or self.trial_extension.max_days < self.trial_extension.min_days
            ):
                continue
            if intent != ChurnIntent.PROCESS_CANCEL:
                effective.add(intent)
        return effective


__all__ = [
    "ChurnIntent",
    "ChurnReason",
    "DEFAULT_ALLOWED_INTENTS",
    "DiscountPolicy",
    "PausePolicy",
    "TenantOfferPolicy",
    "TrialExtensionPolicy",
]
