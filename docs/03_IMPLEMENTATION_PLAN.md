# 03 — Implementation Plan

> **Product:** Churn-Rescue MVP
> **Version:** 1.6 (Phase 4A.3 Closed — Phase 4A.4 Per-Tenant Offer Policy Next)
> **Last Updated:** 2026-12-11

---

## Build Philosophy

This plan is structured as **three sequential phases with hard gates.** No phase begins until the previous phase's verification checkpoint passes. This prevents compounding errors — a Stripe execution bug is 10x harder to debug if the Gemini intent engine isn't verified first.

```
Phase 1                    Phase 2                    Phase 3
┌────────────────┐  GATE  ┌────────────────┐  GATE  ┌────────────────┐
│ FastAPI +      │──────▶│ Stripe         │──────▶│ Next.js        │
│ Gemini +       │ ✅     │ Pause/Discount/│ ✅     │ Embeddable     │
│ Neon DB        │       │ Cancel Engine  │       │ Modal + Snippet│
└────────────────┘       └────────────────┘       └────────────────┘
  ~3-4 days                ~2-3 days                ~3-4 days
```

---

## Phase 1: FastAPI Skeleton + Gemini Intent Engine + Neon DB

**Goal:** A working backend that accepts telemetry, runs a Gemini conversation, and returns classified intents — all testable via `curl` / httpie.

### Step 1.1: Project Scaffolding & Environment Setup

| Task | Details |
|------|---------|
| Initialize `backend/` directory | `app/main.py`, `config.py`, `database.py` |
| Initialize native `uv` project | `uv init` (`pyproject.toml` + `uv.lock`), then `uv add fastapi uvicorn sqlalchemy[asyncio] asyncpg pydantic pydantic-settings google-genai python-dotenv structlog slowapi httpx bcrypt alembic` |
| Create `.env.example` | All env vars with placeholder values |
| Create `.gitignore` | Python + env + IDE patterns |
| Set up Pydantic `Settings` class | `config.py` with `DATABASE_URL`, `GEMINI_API_KEY`, `STRIPE_SECRET_KEY`, `SESSION_SECRET` |
| Verify: `uv run uvicorn app.main:app --reload` starts | Health endpoint returns `{"status": "ok"}` |

**Deliverable:** FastAPI boots, `GET /api/health` returns 200.

### Step 1.2: Neon Database Connection & Schema

| Task | Details |
|------|---------|
| Configure SQLAlchemy async engine | `database.py` with Neon connection string, pool settings per AGENTS.md §4 |
| Create SQLAlchemy models | `models/tenant.py`, `models/session.py` matching the schema in Architecture doc §5 |
| Set up Alembic | `uv run alembic init alembic`, configure for async, create initial migration |
| Run initial migration | Creates `tenants`, `churn_sessions`, `session_messages` tables + pgvector extension |
| Seed a test tenant | Insert a tenant with a known API key hash for development |
| Verify: Connect to Neon and query | `SELECT * FROM tenants` returns seeded row |

**Deliverable:** Alembic migration runs clean against Neon. Tables exist. Test tenant seeded.

### Step 1.3: API Key Authentication Middleware

| Task | Details |
|------|---------|
| Implement API key hashing | `utils/security.py` with bcrypt hash/verify |
| Create FastAPI dependency | `get_current_tenant()` extracts `X-Api-Key`, verifies against DB |
| Add to route dependencies | All `/api/session/*` routes require valid API key |
| Add rate limiting | `slowapi` middleware: 10 req/min per IP on session endpoints |
| Verify: Reject invalid key | 401 response with no key, wrong key |
| Verify: Accept valid key | 200 response with seeded test key |

**Deliverable:** Authentication gate works. Invalid keys are rejected.

### Step 1.4: Session Start Endpoint + Gemini Opening Message

| Task | Details |
|------|---------|
| Create `POST /api/session/start` | Accepts `SessionStartRequest`, validates payload |
| Implement telemetry processing | Calculate `days_inactive` from `last_active_date` |
| Build Gemini system prompt | `services/gemini.py` — inject telemetry into prompt template from Architecture doc §3.1 |
| Call Gemini API | Generate contextual opening message based on user data |
| Persist `ChurnSession` | Insert into Neon with status `ACTIVE`, store telemetry |
| Persist opening message | Insert into `session_messages` with role `assistant` |
| Return `SessionStartResponse` | session_id + AI opening message |
| Verify: Inactive user (>14 days) | AI asks about onboarding/setup |
| Verify: Active user (≤7 days) | AI asks about competitors/features |

**Deliverable:** Session start returns a contextual AI opening message. Data persisted in Neon.

### Step 1.5: Message Exchange + Intent Classification

| Task | Details |
|------|---------|
| Create `POST /api/session/{id}/message` | Accepts `UserMessageRequest` |
| Load conversation history | Fetch previous messages from `session_messages` |
| Build Gemini conversation | Full history + new user message + structured output schema |
| Handle classification vs. follow-up | If `ready_to_classify=true`, extract and validate `IntentClassification` |
| Enforce 5-exchange cap | If `exchange_count >= 5`, force classification on next call |
| Enforce inactive user rule | If `days_inactive > 14` and intent is `OFFER_DISCOUNT`, override to `OFFER_PAUSE` |
| Persist messages and classification | Update `churn_sessions` with intent, confidence, reason |
| Verify: Multi-turn conversation | 2-3 exchanges lead to classification |
| Verify: Confidence threshold | Low confidence (< 0.6) triggers follow-up |
| Verify: Inactive user guard | > 30 days inactive never gets OFFER_DISCOUNT |

**Deliverable:** Full conversation flow works. Intent classification outputs valid structured JSON.

---

### 🔒 Phase 1 Verification Checkpoint

> [!IMPORTANT]
> **All items below must pass before starting Phase 2.**

| # | Verification | Method | Expected Result |
|---|-------------|--------|-----------------|
| 1 | Health endpoint | `curl /api/health` | `200 {"status": "ok"}` |
| 2 | DB connection | Query `tenants` table | Returns seeded tenant |
| 3 | Auth: reject bad key | `curl -H "X-Api-Key: wrong"` | `401 Unauthorized` |
| 4 | Auth: accept good key | `curl -H "X-Api-Key: test-key"` | `200 OK` |
| 5 | Session start (inactive user) | POST with `last_active_date` 21 days ago | AI asks about onboarding |
| 6 | Session start (active user) | POST with `last_active_date` today | AI asks about competitors |
| 7 | Message exchange | POST user message "too expensive" | AI responds with follow-up or classification |
| 8 | Intent classification | Complete conversation | Returns `intent`, `confidence`, `churn_reason_summary` |
| 9 | Inactive guard | Inactive user + "too expensive" | Intent is `OFFER_PAUSE` (never `OFFER_DISCOUNT`); threshold is 14 days |
| 10 | Exchange cap | Send 5 messages | Classification forced, no 6th exchange allowed |
| 11 | Input sanitization | Send 3000-char message | Truncated to 2000, no error |
| 12 | Session expiry | Wait 15 min (or mock) | Session status → `EXPIRED` |

**Gate decision:** Engineer manually runs all 12 checks and documents results. All must pass ✅.

---

## Phase 2: Stripe Execution Engine

**Goal:** The `/api/session/{id}/resolve` endpoint accepts user decisions and executes the correct Stripe billing action.

**Prerequisites:** Phase 1 checkpoint passed. Stripe test-mode API keys configured.

### Step 2.1: Stripe SDK Setup & Configuration

| Task | Details |
|------|---------|
| Install `stripe` via `uv` | `uv add stripe` (updates `pyproject.toml` and `uv.lock`) |
| Configure Stripe client | `services/stripe_engine.py` with `STRIPE_SECRET_KEY` from env |
| Create test fixtures in Stripe Dashboard | Test customer, test subscription, test product/price |
| Implement subscription ID resolution | `resolve_subscription_id()` per Architecture doc §4.6 |
| Verify: List subscriptions for test customer | Returns active subscription |

**Deliverable:** Stripe SDK connected. Can query test subscriptions.

### Step 2.2: Pause Collection Implementation

| Task | Details |
|------|---------|
| Implement `execute_pause()` | Per Architecture doc §4.2 |
| Handle `resumes_at` date calculation | `duration_months * 30` days from now |
| Test with Stripe test mode | Pause a test subscription, verify in Dashboard |
| Verify: Subscription shows "paused" in Stripe | Pause collection active, `resumes_at` set |

**Deliverable:** Pause works against Stripe test mode.

### Step 2.3: Discount Implementation

| Task | Details |
|------|---------|
| Implement `execute_discount()` | Per Architecture doc §4.3 |
| Create coupon + attach to subscription | `percent_off`, `duration=repeating`, `duration_in_months` |
| Test with Stripe test mode | Apply discount, verify in Dashboard |
| Verify: Subscription shows coupon in Stripe | Next invoice reflects discount |

**Deliverable:** Discount creation and attachment works.

### Step 2.4: Cancel Implementation

| Task | Details |
|------|---------|
| Implement `execute_cancel()` | Per Architecture doc §4.4 |
| Cancel at period end (not immediate) | `cancel_at_period_end=True` |
| Test with Stripe test mode | Cancel test subscription, verify in Dashboard |
| Verify: Subscription shows `cancel_at_period_end` | Still active until period end |

**Deliverable:** Cancel at period end works.

### Step 2.5: Resolve Endpoint + Error Handling

| Task | Details |
|------|---------|
| Create `POST /api/session/{id}/resolve` | Accepts `ResolveRequest` (`ACCEPT` / `DECLINE`) |
| Route to correct Stripe action | Based on `intent` + `user_decision` matrix (Architecture doc §4.1) |
| Implement retry logic | One retry with 2s delay on 429/5xx |
| Implement error logging | Store `stripe_error_log` JSONB in `churn_sessions` |
| Implement mandatory fallback cancel | If pause/discount Stripe call fails after retries → execute `cancel_at_period_end=True` as compliance fallback, log `STRIPE_ERROR` |
| Update session status | `COMPLETED` on success, `STRIPE_ERROR` on failure (after fallback cancel executed) |
| Return `ResolveResponse` | Outcome + confirmation message |
| Verify: Accept pause offer | Stripe subscription paused |
| Verify: Decline discount offer | Stripe subscription canceled at period end |
| Verify: Stripe API failure on pause | Fallback cancel executes, session marked `STRIPE_ERROR`, user sees cancellation confirmation |

**Deliverable:** Full resolve flow works with error handling.

---

### 🔒 Phase 2 Verification Checkpoint

> [!IMPORTANT]
> **All items below must pass before starting Phase 3.**

| # | Verification | Method | Expected Result |
|---|-------------|--------|-----------------|
| 1 | Subscription resolution | Call with test `cus_` ID | Returns correct `sub_` ID |
| 2 | Pause: ACCEPT | Resolve with intent=OFFER_PAUSE, decision=ACCEPT | Stripe sub paused, `resumes_at` set |
| 3 | Pause: DECLINE | Resolve with intent=OFFER_PAUSE, decision=DECLINE | Stripe sub canceled at period end |
| 4 | Discount: ACCEPT | Resolve with intent=OFFER_DISCOUNT, decision=ACCEPT | Coupon attached to sub |
| 5 | Discount: DECLINE | Resolve with intent=OFFER_DISCOUNT, decision=DECLINE | Stripe sub canceled at period end |
| 6 | Cancel: auto | Resolve with intent=PROCESS_CANCEL | Stripe sub canceled at period end |
| 7 | Error: retry on 5xx | Simulate Stripe 500 (mock) | Retries once, then executes fallback cancel |
| 8 | Error: fallback cancel | Pause call fails after retry | Fallback `cancel_at_period_end` executes; user sees cancellation confirmation; session = `STRIPE_ERROR` |
| 9 | Session status | After successful resolve | Status = `COMPLETED` |
| 10 | Error status | After failed resolve | Status = `STRIPE_ERROR`, error logged in DB |
| 11 | End-to-end (curl) | Session start → message → classify → resolve | Full flow from curl completes |

**Gate decision:** Engineer manually runs all 11 checks in Stripe test mode and documents results. All must pass ✅.

---

## Phase 3: Next.js Embeddable Modal + Snippet [x] COMPLETE

**Goal:** A production-ready dark-mode chat modal served via iframe, with an embeddable `<script>` snippet that founders install on their site.

**Status:** Complete (Steps 3.1–3.5, CORS hardening, `/expire` cleanup, `build:embed` chaining in `pnpm build`, and Option C UI refinement verified — 17 passing backend `pytest` tests, `churn-rescue.min.js` at `1,447` bytes gzipped, `pnpm lint` + `pnpm build` clean).

- [x] **Step 3.1:** Next.js 16 App Router + `shadcn/ui` (`pnpm` strict TypeScript, `src/types/api.ts`, `src/lib/api-client.ts`, Zod runtime validation)
- [x] **Step 3.2 & 3.3:** `ChurnModal` + isolated `OfferCard.tsx` + `/embed` iframe route (`postMessage` handshake, Turn-1 chips, 2000-char composer hidden on non-chat screens) + **Option C UI polish** (`Inter` font, synced `520px × 720px` modal/iframe dimensions, pinned header, `flex-1 min-h-0 overflow-y-auto` transcript pane)
- [x] **Step 3.4:** Vanilla TS embed snippet (`src/lib/embed.ts` → `public/churn-rescue.min.js` at `3,075` bytes raw / `1,447` bytes gzipped, chained via `build:embed` inside `pnpm build`) + Bootstrap 5 `public/test-host.html`
- [x] **Step 3.5:** Dynamic per-tenant `Origin` enforcement (`403 Forbidden`), `seed_dev.py` local allowlist, `POST /api/session/{session_id}/expire`, `/embed` CSP headers (`'unsafe-eval'` scoped to `NODE_ENV === "development"`), and `tests/test_phase3_cors.py`

---

## Phase 4A: Offer 2 (Lite Tier Downsell) & Offer 3 (Trial Extension) [x] COMPLETE

**Goal:** Expand from 3 intents to 5 intents (`OFFER_DOWNSELL` and `OFFER_TRIAL_EXTENSION`), enforcing backend-first schema locking, server-side `Tenant` truth overrides, and Stripe v17 async mutations.

**Status:** Complete (27 passing backend `pytest` tests, `churn-rescue.min.js` at `1,463` bytes gzipped / `3,144` bytes raw, `pnpm lint` & `pnpm build` clean).

### Part 1: Backend + `pytest` [x]

- [x] **Step 4A.1 — Tenant & Session Schema + Alembic Migration:** Add `lite_price_id`, `lite_plan_name`, `lite_plan_price_usd`, `onboarding_url`, and `max_trial_extension_days` (default `21`) to `Tenant` (`models/tenant.py`), add nullable `subscription_status` (`String(30)`) to `ChurnSession` (`models/session.py`), generate a single Alembic migration, and update `seed_dev.py` to read `DEV_LITE_PRICE_ID` from `.env` alongside dev Lite tier & onboarding values.
- [x] **Step 4A.2 — Strict Pydantic Contracts:** Update `ChurnIntent` (`schemas/intent.py`), `SessionStartRequest` (optional `subscription_status: str | None = None`), `SuggestedAction` (`type`, `target_plan_name`, `target_plan_price_usd`, `trial_extension_days`, `onboarding_url`), and `ResolveResponse` (`"DOWNGRADED"`, `"TRIAL_EXTENDED"`, optional `onboarding_url`).
- [x] **Step 4A.3 — Gemini Priority Hierarchy & Truth Overrides:** Update `services/gemini.py` system prompt + `GEMINI_RESPONSE_SCHEMA` with the 5-level offer-routing priority hierarchy; always override `target_plan_name`, `target_plan_price_usd`, and `onboarding_url` from the PostgreSQL `Tenant` record and clamp `trial_extension_days` to `7..tenant.max_trial_extension_days`.
- [x] **Step 4A.4 — Stripe v17 Downsell & Trial Extension:** Update `services/stripe_engine.py` and `api/session.py` to support `status` in `("active", "trialing")`, use `sub["items"]["data"][0]["id"]` (never `sub.items`), implement `apply_downsell()` and `apply_trial_extension()` with `proration_behavior="none"`, deterministic idempotency keys, 1 retry on 429/5xx, and mandatory fallback `cancel_at_period_end=True`.
- [x] **Step 4A.5 — Phase 4A Backend `pytest` Gate:** Add comprehensive tests covering `OFFER_DOWNSELL`, `OFFER_TRIAL_EXTENSION`, `Tenant` truth overrides, `trial_extension_days` clamping, `trialing` subscription resolution, `sub["items"]["data"][0]["id"]` indexing, and mandatory fallback cancel.

### Part 2: Frontend Sync [x]

- [x] **Step 4A.6 — Types & Zod Sync:** Update `frontend/src/types/api.ts` to match backend schemas 1-to-1 (`OFFER_DOWNSELL`, `OFFER_TRIAL_EXTENSION`, `"DOWNGRADED"`, `"TRIAL_EXTENDED"`, `onboarding_url`, `subscription_status`).
- [x] **Step 4A.7 — `OfferCard.tsx` & `ChurnModal.tsx`:** Add `OFFER_DOWNSELL` and `OFFER_TRIAL_EXTENSION` cards in `OfferCard.tsx` and render optional `onboarding_url` CTA on `CONFIRMED` screen in `ChurnModal.tsx`.
- [x] **Step 4A.8 — `embed.ts` & `test-host.html`:** Support optional `subscriptionStatus` in `ChurnRescueInitConfig` / `embed.ts` and add downsell/trial simulation presets in `public/test-host.html`.
- [x] **Step 4A.9 — Frontend Gate:** Run `pnpm lint` and `pnpm build` (rebuilding `churn-rescue.min.js` < 15 KB gzipped) with 0 errors and 0 warnings.

---

## Phase 4A.1: Bounded Multi-Offer Engine (Primary + Optional Alternative) [x] COMPLETE

**Goal:** Enable Gemini to return 1 Primary Offer plus at most 1 bounded `AlternativeOffer` (e.g. finished project → Pause primary + Lite Downsell alternative), validated end-to-end without requiring any DB migration.

**Status:** Complete (`32` passing backend `pytest` tests, `churn-rescue.min.js` at `1,463` bytes gzipped / `3,144` bytes raw, `pnpm lint` & `pnpm build` clean).

### Part 1: Backend + `pytest` [x]

- [x] **Step 4A.1.1 — Multi-Offer Schemas:** Add `AlternativeOffer` (`intent`, `suggested_action`) and `alternative_offer: AlternativeOffer | None = None` on `IntentClassification` (`schemas/session.py`), and add optional `selected_intent: ChurnIntent | None = None` on `ResolveRequest`.
- [x] **Step 4A.1.2 — Gemini Prompt, Schema & Dual-Slot Sanitization:** Update `services/gemini.py` system prompt (finished-project Pause-first hierarchy, bounded choice rule, copy alignment rule, banned-jargon rule) and `GEMINI_RESPONSE_SCHEMA` with nullable `alternative_offer`. Apply `Tenant` truth overrides (`Decimal` → `float`), `lite_price_id` fallback, `trial_extension_days` clamping, and `days_inactive > 14` discount rules to both primary and `alternative_offer`, dropping `alternative_offer` under all 4 conflict/dedup/cancel rules.
- [x] **Step 4A.1.3 — `/resolve` Anti-Tampering & Sanitized `gemini_raw` Persistence:** Persist post-override sanitized `classification` (including `alternative_offer`) in `session_messages.gemini_raw`; validate `selected_intent` on `/resolve` against stored offers (returning `400 Bad Request` on tampered intents without calling Stripe), execute the selected offer's Stripe mutation, update `session.intent = chosen_intent`, and preserve `409 Conflict` without fallback cancel.
- [x] **Step 4A.1.4 — Backend `pytest` Gate:** Extend `tests/test_phase4a_offers.py` covering dual-slot sanitization, 4 drop rules, `selected_intent` routing for `alternative_offer`, HTTP `400` anti-tampering rejection, and `409` preservation.

### Part 2: Frontend Sync [x]

- [x] **Step 4A.1.5 — Frontend Types & Client Sync:** Add `AlternativeOffer` and `alternative_offer` to `frontend/src/types/api.ts`, add `selected_intent` to `ResolveRequest`, and verify `api-client.ts` passes `selected_intent` cleanly.
- [x] **Step 4A.1.6 — Bounded Offer Stack UI (`OfferCard.tsx` & `ChurnModal.tsx`):** Render 1 Primary offer card + compact optional Alternative offer card with per-button loading spinner (`loadingAction`) and ONE shared `"No thanks, cancel subscription"` action; support `409` `"Back"` recovery returning to the offer stack so the subscriber can accept the alternative offer.
- [x] **Step 4A.1.7 — Host Simulator Preset Cleanup (`public/test-host.html`):** Ensure all presets cleanly reset sticky `customContext` and `subscriptionStatus` when switching scenarios.
- [x] **Step 4A.1.8 — Frontend Gate:** Run `pnpm lint` and `pnpm build` (rebuilding `churn-rescue.min.js` < 15 KB gzipped) with 0 errors and 0 warnings.

---

## Phase 4A.2: Instant Turn-1 Latency Upgrade [x] COMPLETE

**Goal:** Eliminate Turn-1 modal wait time via deterministic `/start` greetings (no Gemini call on `/start`), optimistic Turn-1 rendering with `startPromiseRef` concurrency safety, and hidden `/embed` iframe pre-warming without ghost sessions.

### Part 1: Backend + `pytest` [x]

- [x] **Step 4A.2.1 — Deterministic Turn-1 Greeting (`app/services/telemetry.py`):** Implement `build_opening_message(...)` following the locked 4-branch priority order (`trialing`, trimmed `custom_context.usage_note`, `days_inactive > 14`, default `{plan_label}` fallback).
- [x] **Step 4A.2.2 — Gemini-Free `/start` (`app/api/session.py`):** Replace the Gemini call in `POST /api/session/start` with `build_opening_message(...)`, keeping `ChurnSession` persistence, `SessionMessage` opening row insertion, and `SessionStartResponse` unchanged.
- [x] **Step 4A.2.3 — Turn-1 Backend `pytest` Gate:** Add unit + `/start` route tests covering all 4 copy branches and asserting `call_gemini` / `_client.models.generate_content` is called `0` times during `POST /api/session/start`.

### Part 2: Frontend + `embed.ts` [x]

- [x] **Step 4A.2.4 — Shared Turn-1 Helper (`frontend/src/lib/opening-message.ts`):** Implement the 1-to-1 TypeScript mirror of `build_opening_message(...)` (strict TypeScript, zero `any`).
- [x] **Step 4A.2.5 — Optimistic `ChurnModal.tsx`:** Render the deterministic Turn-1 greeting and Turn-1 quick-reply chips immediately on `CHURN_RESCUE_INIT`; fire `/start` in the background tracked by `startPromiseRef`, queue fast Turn-1 replies onto `startPromiseRef`, handle `/start` failures (e.g. `403`) cleanly without sending `/message`, and fire background `/expire` if dismissed before `/start` finishes.
- [x] **Step 4A.2.6 — Hidden Pre-Warmed Iframe & Clean Reopen (`frontend/src/lib/embed.ts` & `/embed`):** Pre-warm hidden `<iframe src="${modalOrigin}/embed">` on `init()` (no query params, zero `/start` calls until `open()`), track `CHURN_RESCUE_READY` ahead of `open()`, and send clean resettable `CHURN_RESCUE_INIT` envelopes on repeated opens.
- [x] **Step 4A.2.7 — Frontend Gate:** Run `pnpm lint` and `pnpm build` in `frontend/`, verifying `0` errors, `0` warnings, and `public/churn-rescue.min.js` stays under `15` KB gzipped.

---

## Phase 4A.3: Light-Shell Homepage & Interactive Playground (`/`) [x] COMPLETE

**Goal:** Deliver an editorial light-shell landing page at `/` featuring a live 4-persona interactive playground backed by server-only Next.js demo proxy routes (no browser API key exposure, zero live Stripe mutations).

### Part 1: Server-Side Demo Proxy & Modal Adapter [x]

- [x] **Step 4A.3.1 — Server Demo Proxy Routes (`frontend/src/lib/demo-proxy.ts` & `src/app/api/demo/*`):** Create shared server helper + 4 App Router Route Handlers (`/api/demo/start`, `/api/demo/message`, `/api/demo/expire`, `/api/demo/resolve`) forwarding `X-Api-Key` (`DEMO_TENANT_API_KEY`) and `Origin` (`DEMO_ALLOWED_ORIGIN`) to `BACKEND_API_URL` (returning `503` if unconfigured); `/api/demo/resolve` simulates Stripe v17 outcomes with `sub_demo1234567890` and fires best-effort `/expire` cleanup. Update `frontend/.env.example`.
- [x] **Step 4A.3.2 — Client Transport & Stripe Payload Preview (`src/lib/api-client.ts`, `src/lib/stripe-preview.ts`):** Add typed playground client functions targeting `/api/demo/*` and a pure helper generating realistic Stripe v17 API payload previews from the active `IntentClassification`.
- [x] **Step 4A.3.3 — Modal Adapter Props (`ChurnModal.tsx`):** Add optional `transport?: "embed" | "playground"`, `onLifecycleEvent`, `externalPrompt`, and `onResetRequest` props to `ChurnModal.tsx` while keeping `/embed` and `embed.ts` behavior completely unchanged.

### Part 2: Light-Shell Homepage & 4-Persona Playground UI [x]

- [x] **Step 4A.3.4 — Personas & Playground Grid (`src/lib/personas.ts` & `src/components/Playground/PlaygroundSection.tsx`):** Implement the 4 subscriber personas (`cus_DemoPlayground01`), 12-column `#playground` (Left 7 cols: 2×2 pure-white persona cards + dark `#0c0c0e` tabbed `Engine Status | Live Telemetry JSON | Stripe v17 API Payload` inspector; Right 5 cols: `#f4f4f5` bezel framing matte `#0a0a0a` `<ChurnModal transport="playground" />`).
- [x] **Step 4A.3.5 — Editorial `/` Homepage (`src/app/page.tsx` & `CodeSnippetCard.tsx`):** Assemble the 4-section `#fafafa` homepage: compact calm-copy Hero (4 monospace spec pills + 2 CTAs), `#playground`, 3-column pure-white `#architecture` strip (`divide-zinc-200`), and `#integrate` dark `#0c0c0e` `index.html` snippet card with Copy button + minimal footer linking to `/test-host.html`.
- [x] **Step 4A.3.6 — Frontend Gate:** Run `pnpm lint` and `pnpm build` in `frontend/` with `0` errors, `0` warnings, and confirm `public/churn-rescue.min.js` stays under `15` KB gzipped.

---

## Phase 4A.4: Per-Tenant Offer Policy Isolation & Deterministic Offer Router [x] COMPLETE

**Goal:** Enforce strict per-tenant retention offer allowlists/caps via `tenants.offer_policy` JSONB, guarantee cross-tenant `ChurnSession` isolation, and decouple factual Gemini `churn_reason` classification from deterministic Python offer routing.

- [x] **Step 4A.4.1 — Alembic `offer_policy` Migration (`models/tenant.py`, `alembic/versions/`, `seed_dev.py`):** Add `offer_policy` (`JSONB`, non-null with V1 backward-compatible default policy) to `Tenant`, generate and apply the Alembic migration, and ensure `seed_dev.py` populates a valid default policy.
- [x] **Step 4A.4.2 — Strict `TenantOfferPolicy` Schema & Cross-Tenant Scoping (`schemas/policy.py` / `schemas/session.py`, `api/session.py`):** Define strict Pydantic `TenantOfferPolicy` (`allowed_intents`, `allow_alternative_offer`, pause/discount/trial numeric bounds) and enforce `ChurnSession.id == session_id` + `ChurnSession.tenant_id == current_tenant.id` across `/message`, `/resolve`, and `/expire` (returning `404` on cross-tenant access).
- [x] **Step 4A.4.3 — Decoupled `churn_reason`, Deterministic Policy Router & Turn-1 Alignment (`services/gemini.py`, `services/telemetry.py`, `api/session.py`):** Constrain Gemini's dynamic `response_schema` to the tenant's enabled offers + factual `churn_reason`, route `(churn_reason, telemetry, tenant.offer_policy)` deterministically in Python with `confidence >= 0.75` ambiguity gating, `days_inactive > 14` discount prohibition, cap enforcement, safe `ai_message` override rewriting, and policy-gated Turn-1 greetings in `build_opening_message(...)`.
- [x] **Step 4A.4.4 — Multi-Tenant Isolation & Policy Router `pytest` Gate:** Add backend tests verifying cross-tenant `404` isolation, disabled offer filtering, cap clamping, ambiguity deferral (`< 0.75` / `AMBIGUOUS`), `days_inactive > 14` no-discount enforcement, override copy safety, Turn-1 policy alignment, and full `uv run pytest -v` pass.

---

## Phase 4B: Offer 4 (SLA Credit + RAG) & Offer 5 (Feature Unlock Webhook) [ ] DEFERRED

- [ ] **Offer 4 (SLA Credit + pgvector RAG):** Ingest tenant docs/changelogs into `pgvector` for outage/reliability troubleshooting + Stripe credit balance adjustment.
- [ ] **Offer 5 (Feature Unlock Webhook):** Signed outbound webhook to tenant backend to unlock gated features/seats upon retention acceptance.

---

## Phase 4C: Stripe Commission Webhook Ledger [ ] DEFERRED

- [ ] **90-Day Commission Attribution:** Implement `invoice.payment_succeeded` handling in `api/webhook.py` to track saved MRR over a 90-day attribution window in a commission ledger table.

---

## Timeline Summary

| Phase | Duration | Key Output |
|-------|----------|------------|
| Phase 1: Backend + AI | 3-4 days | FastAPI + Gemini + Neon DB, testable via curl |
| Phase 2: Stripe Engine | 2-3 days | Pause/Discount/Cancel execution with error handling |
| Phase 3: Frontend + Embed | 3-4 days | Next.js dark-mode modal + embeddable snippet |
| **Total** | **8-11 days** | **Production-ready MVP** |

---

## Risk Register

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|------------|
| Gemini latency > 4s | Medium | High | Set 8s timeout, return static fallback if exceeded |
| Stripe API rate limits | Low | Medium | Implement retry with backoff; V1 volume is low |
| Neon cold starts | Medium | Low | `pool_pre_ping=True` handles transparently |
| Snippet CSS conflicts | Medium | Medium | iframe isolation (ADR-04) eliminates this |
| Incorrect intent classification | Medium | High | Inactive user guard (server-side override); confidence threshold |
| Stripe webhook signature mismatch | Low | High | Use official SDK `construct_event()`; test in Stripe CLI |
