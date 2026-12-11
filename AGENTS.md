# AGENTS.md — Churn-Rescue MVP Engineering Standards

> **Project:** Churn-Rescue MVP (B2B SaaS)
> **Last Updated:** 2026-12-11
> **Status:** Phase 4A.3 Complete — Ready for Phase 4A.4 (Per-Tenant Offer Policy & Deterministic Offer Router)
>
> **Verified Phase 4A.3 Baseline:** 35 passing backend `pytest` tests, `churn-rescue.min.js` at `1,744` bytes gzipped (`3,944` bytes raw), `pnpm lint` & `pnpm build` clean, Light-Shell Editorial `/` Homepage + 4-Persona Playground + `/api/demo/*` server proxy verified.

---

## 1. Tech Stack (Locked for V1)

| Layer             | Technology                | Version Constraint     | Notes                                                    |
| ----------------- | ------------------------- | ---------------------- | -------------------------------------------------------- |
| **Frontend**      | Next.js (App Router)      | ≥ 14.x                | TypeScript strict mode; embeddable modal + snippet       |
| **Backend**       | FastAPI                   | ≥ 0.110               | Python 3.11+; async endpoints only                       |
| **Database**      | PostgreSQL + pgvector     | PG 16 via Neon         | Neon serverless driver; connection pooling required       |
| **AI/LLM**       | Google Gemini API         | `gemini-2.0-flash` or higher | Structured output via `response_schema`           |
| **Payments**      | Stripe API                | API version `2024-06-20`+ | Pause Collection, Coupons, Subscription Cancel        |
| **ORM**           | SQLAlchemy 2.x (async)    | ≥ 2.0                 | Mapped classes with `Mapped[]` typing                    |
| **Validation**    | Pydantic v2               | ≥ 2.6                 | All request/response models; `model_config = {"strict": True}` |
| **HTTP Client**   | `httpx` (async)           | ≥ 0.27                | For Stripe SDK fallback and Gemini REST calls            |
| **Pkg Manager**   | `uv` (native project)     | Latest                | Managed via `pyproject.toml` + `uv.lock`                 |

### Backend Run Commands (`uv`)

This backend is a native `uv` project managed via `pyproject.toml` and `uv.lock`. All dependency management and command executions MUST use `uv`:

```bash
# Initialize project (one-time setup)
uv init

# Add a new dependency (updates pyproject.toml and uv.lock)
uv add <package>

# Sync virtual environment from uv.lock
uv sync

# Run database migrations
uv run alembic upgrade head

# Seed development tenant
uv run python seed_dev.py

# Start FastAPI development server
uv run uvicorn app.main:app --reload
```

### Explicitly Out-of-Scope Technologies

- ❌ No Razorpay, Paddle, or Lemon Squeezy integrations
- ❌ No voice/audio pipelines (Whisper, Deepgram, etc.)
- ❌ No Redis/Celery — use in-process async for V1
- ❌ No Docker/K8s — deploy directly to Vercel (frontend) + Railway/Render (backend)
- ❌ No founder-facing analytics dashboard

---

## 2. TypeScript Rules (Frontend)

```jsonc
// tsconfig.json — enforced settings
{
  "compilerOptions": {
    "strict": true,
    "noUncheckedIndexedAccess": true,
    "noImplicitReturns": true,
    "exactOptionalPropertyTypes": true,
    "forceConsistentCasingInFileNames": true
  }
}
```

### Mandatory Conventions

1. **No `any` type.** Use `unknown` and narrow with type guards. CI must fail on `any`.
2. **All API payloads** must have a corresponding `interface` or `type` defined in `src/types/api.ts`.
3. **All React components** must be typed with explicit `Props` interfaces — no inline destructuring without a named type.
4. **Zod schemas** for runtime validation of any data crossing a trust boundary (embed snippet → modal, modal → API).
5. **Enum-like unions** for intent categories (5 intents in Phase 4A):
   ```typescript
   type ChurnIntent =
     | "OFFER_PAUSE"
     | "OFFER_DISCOUNT"
     | "OFFER_DOWNSELL"
     | "OFFER_TRIAL_EXTENSION"
     | "PROCESS_CANCEL";
   ```

---

## 3. Python / Pydantic Rules (Backend)

### Pydantic Model Standards

```python
from pydantic import BaseModel, Field, ConfigDict

class SessionStartRequest(BaseModel):
    """Every request/response model MUST inherit BaseModel with strict config."""
    model_config = ConfigDict(strict=True, frozen=True)

    stripe_customer_id: str = Field(..., pattern=r"^cus_[a-zA-Z0-9]+$")
    subscription_tier: str = Field(..., min_length=1)
    subscription_status: str | None = Field(default=None, max_length=30)
    last_active_date: date
    monthly_spend_usd: float = Field(..., ge=0, le=100000)
    custom_context: dict[str, str] | None = Field(default=None, max_length=10)
```

### Mandatory Conventions

1. **All FastAPI route handlers** must declare explicit `response_model` with Pydantic v2 models.
2. **No raw `dict` returns** from endpoints — always serialize through a Pydantic model.
3. **All database models** use SQLAlchemy 2.x `Mapped[]` annotations, never legacy `Column()` without type hints.
4. **All Stripe object IDs** must be validated with regex patterns (`^cus_`, `^sub_`, `^pi_`, etc.).
5. **Enum for intents** — use `StrEnum` (5 intents in Phase 4A):
   ```python
   from enum import StrEnum

   class ChurnIntent(StrEnum):
       OFFER_PAUSE = "OFFER_PAUSE"
       OFFER_DISCOUNT = "OFFER_DISCOUNT"
       OFFER_DOWNSELL = "OFFER_DOWNSELL"
       OFFER_TRIAL_EXTENSION = "OFFER_TRIAL_EXTENSION"
       PROCESS_CANCEL = "PROCESS_CANCEL"
   ```

### Phase 4A Engineering Guardrails (NON-NEGOTIABLE)

1. **Backend-first contract lock:** Implement and `pytest` all backend Pydantic schemas, ORM migrations, and Stripe mutations before syncing `frontend/src/types/api.ts` and `OfferCard.tsx`.
2. **Server-side truth override:** `target_plan_name`, `target_plan_price_usd`, and `onboarding_url` MUST always be sourced/overridden from the PostgreSQL `Tenant` record (never trusted from LLM output); cast `Decimal` → `float(tenant.lite_plan_price_usd)` under `ConfigDict(strict=True)`, and clamp `trial_extension_days` between `7` and `tenant.max_trial_extension_days`.
3. **Stripe v17 async rule:** Always index subscription items via dict access `sub["items"]["data"][0]["id"]` (never `sub.items`, which collides with Python's `dict.items()` method), and allow `status` in `("active", "trialing")` during subscription lookup.

### Phase 4A.1 Multi-Offer Guardrails (NON-NEGOTIABLE)

1. **Bounded choice:** Return 1 Primary Offer plus at most 1 optional `AlternativeOffer` (never 3+ offers, never an alternative on `PROCESS_CANCEL`).
2. **Dual-slot server sanitization:** Run `Tenant` DB truth overrides (`Decimal` → `float` cast), `lite_price_id is None` fallback, `trial_extension_days` clamping, and `days_inactive > 14` no-discount enforcement on BOTH primary and `alternative_offer`; drop `alternative_offer` (`None`) if primary or alternative is `PROCESS_CANCEL`, if `days_inactive > 14` and alternative is `OFFER_DISCOUNT`, or if both slots share the same intent after overrides.
3. **Anti-tampering `/resolve` check:** `ResolveRequest.selected_intent` (optional, defaults to primary `session.intent`) MUST match either the stored server-sanitized primary offer or `alternative_offer` in `session_messages.gemini_raw`; reject tampered values with HTTP `400 Bad Request` without calling Stripe.
4. **Subscriber copy rule:** Ban internal SaaS jargon (`"downsell"`, `"churn"`, `"retention offer"`, `"telemetry"`) from `ai_message`, and ensure `ai_message` only mentions offers actually present in `classification`.

### Phase 4A.2 Turn-1 Performance Guardrails (NON-NEGOTIABLE)

1. **No Gemini on `/start`:** `POST /api/session/start` MUST generate the Turn-1 opening message deterministically in Python (`build_opening_message`) without calling Gemini; Gemini runs starting at Turn 2 (`POST /api/session/{id}/message`).
2. **Zero ghost sessions on pre-warm:** `embed.ts` pre-warms the hidden `/embed` iframe on `init()` (keeping `src` strictly `.../embed` with zero query params, hidden with `visibility: hidden; opacity: 0; pointer-events: none; aria-hidden="true"`, and toggling `visibility: visible` on `open()` so keyboard `Tab` focus cannot enter the closed iframe), but MUST NOT trigger `POST /api/session/start` until `open()` fires `CHURN_RESCUE_INIT`.
3. **Optimistic safety:** `ChurnModal.tsx` renders the matching deterministic Turn-1 greeting and quick-reply chips immediately while `/start` runs in the background; fast clicks await `startPromiseRef`, `/start` failures (e.g. `403`) immediately flip to the error state and block `/message`, and early dismissal before `/start` resolves expires the newly minted `session_id` in the background.
4. **Shared deterministic Turn-1 copy contract:** Evaluated in strict priority order on both backend (`telemetry.build_opening_message`) and frontend (`opening-message.ts`) using only fields present in both `ChurnRescueInitConfig` and `SessionStartRequest` (with `days_inactive` computed using UTC calendar-day math `today_utc - last_active_date`, clamped `>= 0`, on both sides to prevent timezone off-by-one drift):
   1. `subscription_status == "trialing"` → `"I noticed you're still on your trial—did you run into a setup blocker, or do you just need a bit more time to evaluate?"`
   2. Non-empty trimmed `custom_context.usage_note` → `"I noticed you're only using part of your current plan—are you looking to cut down unused capacity, or did something else change?"`
   3. `days_inactive is not None and days_inactive > 14` → `"I noticed you haven't logged in for a few weeks—are you wrapping up a project, taking a break, or running into something we can help with?"`
   4. Default active user → `"Before you cancel your {plan_label}, what's the main reason it's no longer working for you?"` (`{plan_label}` = trimmed `subscription_tier` if non-empty, else `"subscription"`).

### Phase 4A.3 Public Playground & UI Guardrails (NON-NEGOTIABLE)

1. **Server-only demo credentials:** The public `/` playground MUST call Next.js App Router Route Handlers (`/api/demo/start`, `/api/demo/message`, `/api/demo/expire`, `/api/demo/resolve`) reading `BACKEND_API_URL`, `DEMO_TENANT_API_KEY`, and `DEMO_ALLOWED_ORIGIN` strictly on the server — NEVER expose a tenant API key in `NEXT_PUBLIC_*` or browser JS.
2. **No live Stripe mutations from public playground:** `/api/demo/resolve` MUST simulate the Stripe v17 execution response (`PAUSED`, `DISCOUNTED`, `DOWNGRADED`, `TRIAL_EXTENDED`, `CANCELLED`) using `sub_demo1234567890` (`^sub_[a-zA-Z0-9]+$`) and fire best-effort `/expire` cleanup on FastAPI so public visitors cannot mutate shared Stripe Sandbox customers.
3. **Embed isolation & theme boundary:** `frontend/src/lib/embed.ts` and `frontend/src/app/embed/page.tsx` MUST remain untouched in behavior and matte-dark appearance. Scope the light-mode page canvas (`#fafafa`) strictly to the `/` homepage wrapper rather than mutating `/embed` root dark backgrounds.
4. **Locked Light-Shell + Dark-Focal UI system:** Pure neutral `zinc` scale (no mixing `slate`/`gray`/`stone`): `#fafafa` canvas, `#ffffff` cards with `1px` `#e4e4e7` borders and subtle hairline shadows (`0 1px 2px rgba(0,0,0,0.04)`), `#f4f4f5` bezel framing the matte `#0a0a0a` `<ChurnModal>`, dark `#0c0c0e` Engine Inspector and `index.html` code card, solid ink-black primary CTAs (`bg-zinc-950 text-white`), and calm revenue-preservation B2B copy (no AI hype, zero purple/neon gradients, zero fake customer logos or invented metrics).

### Phase 4A.4 Per-Tenant Offer Policy & Anti-Misqualification Guardrails (NON-NEGOTIABLE)

1. **Explicit per-tenant `offer_policy` (`JSONB`):** Every `Tenant` record stores a strict `TenantOfferPolicy` (`allowed_intents`, `allow_alternative_offer`, `pause.max_months`, `discount.max_percent`, `discount.max_months`, `trial_extension.min_days`, `trial_extension.max_days`). Default policy preserves existing V1 behavior (`OFFER_PAUSE`, `OFFER_DISCOUNT`, `OFFER_DOWNSELL`, `OFFER_TRIAL_EXTENSION` enabled) for backward compatibility, while custom tenant policies strictly restrict enabled offers and ceilings.
2. **Strict cross-tenant session isolation:** Every session lookup (`/message`, `/resolve`, `/expire`) MUST filter by BOTH `ChurnSession.id == session_id` AND `ChurnSession.tenant_id == current_tenant.id` (returning `404` on cross-tenant access).
3. **Decoupled Reason Classification + Deterministic Offer Routing:** Gemini classifies the subscriber's factual `churn_reason` (`TEMPORARY_BREAK`, `LOW_USAGE`, `PRICE_OBJECTION`, `SETUP_BLOCKER`, `HARD_CANCEL`, `AMBIGUOUS`) with a dynamic `response_schema` constrained to `tenant`'s enabled offers, and a deterministic Python policy router maps `(churn_reason, telemetry, tenant.offer_policy)` to the exact `IntentClassification` (enforcing `confidence >= 0.75` ambiguity gating, `days_inactive > 14` discount prohibition, tenant numeric caps, and safe `ai_message` alignment whenever Python overrides an offer).
4. **Turn-1 policy alignment:** `telemetry.build_opening_message` only triggers the `usage_note` opening if `OFFER_DOWNSELL` is enabled for the tenant (with `lite_price_id` configured), and only triggers the `trialing` opening if `OFFER_TRIAL_EXTENSION` is enabled.

---

## 4. Neon PostgreSQL Connection Handling

### Connection String Format

```
postgresql+asyncpg://<user>:<password>@<endpoint>.neon.tech/<dbname>?sslmode=require
```

### Rules

1. **Connection string** is stored in `DATABASE_URL` env var. Never hardcode.
2. **Always use `sslmode=require`** — Neon rejects unencrypted connections.
3. **Connection pooling** — use SQLAlchemy `create_async_engine` with:
   ```python
   engine = create_async_engine(
       settings.DATABASE_URL,
       pool_size=5,          # Neon free tier limit
       max_overflow=2,
       pool_pre_ping=True,   # Handle Neon cold starts
       pool_recycle=300,      # Recycle connections every 5 min
   )
   ```
4. **Neon serverless cold starts** can take 1-3s. The `pool_pre_ping=True` setting handles this transparently.
5. **Migrations** — use Alembic with async support. Migration files are committed to `backend/alembic/versions/`.
6. **pgvector extension** — `CREATE EXTENSION IF NOT EXISTS vector;` in the initial migration (reserved for V2 similarity search; schema is prepped in V1).

---

## 5. Security Rules (NON-NEGOTIABLE)

### 🔴 Secret Management

| Secret                 | Env Var Name            | Allowed Scope        |
| ---------------------- | ----------------------- | -------------------- |
| Stripe Secret Key      | `STRIPE_SECRET_KEY`     | Backend ONLY         |
| Stripe Webhook Secret  | `STRIPE_WEBHOOK_SECRET` | Backend ONLY         |
| Gemini API Key         | `GEMINI_API_KEY`        | Backend ONLY         |
| Neon Database URL      | `DATABASE_URL`          | Backend ONLY         |
| Session HMAC Key       | `SESSION_SECRET`        | Backend ONLY         |
| Stripe Publishable Key | `NEXT_PUBLIC_STRIPE_PK` | Frontend (safe)      |

### Rules

1. **NEVER expose `STRIPE_SECRET_KEY` or `GEMINI_API_KEY` to the frontend.** All LLM and Stripe calls are proxied through FastAPI.
2. **No secrets in `NEXT_PUBLIC_*` env vars** except the Stripe publishable key.
3. **No secrets in git.** Use `.env.local` (gitignored) for development. Use platform env vars for production.
4. **All `.env` files** are listed in `.gitignore` from project initialization.
5. **API authentication** — the embeddable snippet authenticates with a per-tenant API key (hashed, stored in Neon) passed via `X-Api-Key` header.
6. **CORS** — FastAPI CORS middleware is configured with an explicit allowlist of tenant domains. No `allow_origins=["*"]` in production.
7. **Rate limiting** — `slowapi` middleware: 10 requests/min per IP on `/api/session/*` endpoints.
8. **Input sanitization** — all user chat messages are truncated to 2000 chars before Gemini ingestion.
9. **Stripe webhook verification** — every incoming webhook MUST be verified with `stripe.Webhook.construct_event()` using `STRIPE_WEBHOOK_SECRET`. Never process unverified payloads.

---

## 6. Project Structure

```
ai_churn_retention/
├── AGENTS.md
├── docs/
│   ├── 01_PRODUCT_REQUIREMENTS.md
│   ├── 02_ARCHITECTURE_AND_DECISIONS.md
│   └── 03_IMPLEMENTATION_PLAN.md
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI app factory
│   │   ├── config.py            # Pydantic Settings (env parsing)
│   │   ├── database.py          # Async engine + session factory
│   │   ├── models/              # SQLAlchemy ORM models
│   │   │   ├── __init__.py
│   │   │   ├── session.py       # ChurnSession model
│   │   │   └── tenant.py        # Tenant (API key holder)
│   │   ├── schemas/             # Pydantic request/response models
│   │   │   ├── __init__.py
│   │   │   ├── session.py
│   │   │   └── intent.py
│   │   ├── api/                 # Route handlers
│   │   │   ├── __init__.py
│   │   │   ├── session.py       # /api/session/*
│   │   │   ├── webhook.py       # /api/webhook/stripe
│   │   │   └── health.py        # /api/health
│   │   ├── services/            # Business logic
│   │   │   ├── gemini.py        # Gemini prompt + intent classification
│   │   │   ├── stripe_engine.py # Pause/Discount/Cancel execution
│   │   │   └── telemetry.py     # Context assembly for Gemini
│   │   └── utils/
│   │       ├── security.py      # API key hashing, HMAC
│   │       └── errors.py        # Structured error responses
│   ├── alembic/                 # Database migrations
│   ├── alembic.ini
│   ├── pyproject.toml           # Native uv project manifest
│   ├── uv.lock                  # Locked dependency graph
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── app/                 # Next.js App Router pages
│   │   ├── components/
│   │   │   └── ChurnModal/      # The dark-mode chat modal
│   │   ├── types/
│   │   │   └── api.ts           # Shared API type definitions
│   │   ├── lib/
│   │   │   ├── api-client.ts    # Typed fetch wrapper
│   │   │   └── embed.ts         # Embeddable snippet entry point
│   │   └── styles/
│   │       └── modal.css        # Modal-specific styles
│   ├── public/
│   │   └── churn-rescue.min.js  # Built embeddable snippet
│   ├── tsconfig.json
│   ├── package.json
│   └── .env.example
└── .gitignore
```

---

## 7. Git & Code Review Rules

1. **Commit messages** follow Conventional Commits: `feat:`, `fix:`, `docs:`, `chore:`.
2. **No force pushes** to `main`.
3. **Every PR** must include the relevant doc update if the change affects schemas, env vars, or API contracts.
4. **Branch naming:** `phase-{n}/{feature-slug}` (e.g., `phase-1/gemini-intent-engine`).

---

## 8. Error Handling Philosophy

1. **Never swallow exceptions silently.** Every `try/except` must log the error with `structlog`.
2. **Stripe errors** → retry once with exponential backoff, then fall through to `PROCESS_CANCEL` (see Architecture doc §4.3).
3. **Gemini errors** → return a graceful fallback response to the user; never expose raw LLM errors.
4. **Database errors** → return `503 Service Unavailable` with a retry hint.
