# 03 — Implementation Plan

> **Product:** Churn-Rescue MVP
> **Version:** 1.1 (Corrections: fallback logic, inactive threshold, pause cap)
> **Last Updated:** 2026-11-30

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

## Phase 3: Next.js Embeddable Modal + Snippet

**Goal:** A production-ready dark-mode chat modal served via iframe, with an embeddable `<script>` snippet that founders install on their site.

**Prerequisites:** Phase 2 checkpoint passed. Backend fully functional via curl.

### Step 3.1: Next.js Project Setup

| Task | Details |
|------|---------|
| Initialize Next.js app in `frontend/` | App Router, TypeScript strict mode |
| Configure `tsconfig.json` | Per AGENTS.md §2 strict settings |
| Set up API types | `src/types/api.ts` — all request/response interfaces from Architecture doc §2 |
| Set up API client | `src/lib/api-client.ts` — typed `fetch` wrapper with error handling |
| Create Zod schemas | Runtime validation for API responses |
| Verify: `pnpm dev` starts | Next.js dev server boots clean |

**Deliverable:** Next.js app scaffolded with strict types.

### Step 3.2: Chat Modal Component

| Task | Details |
|------|---------|
| Create `ChurnModal` component | `src/components/ChurnModal/` |
| Dark-mode design | Dark background (#0a0a0a), rounded message bubbles, monochrome palette |
| Message input | Text input with send button, 2000-char limit, Enter to send |
| Message display | User messages (right, blue), AI messages (left, gray) |
| Loading state | Typing indicator while waiting for Gemini response |
| Offer display | When intent classified, show ACCEPT/DECLINE buttons |
| Confirmation screen | "Subscription paused for 3 months" with auto-close |
| Error state | "Something went wrong" with retry button |
| Responsive design | Works on mobile (min-width: 320px) |
| Verify: Visual review | Modal renders correctly in dark mode |

**Deliverable:** Chat modal component is visually complete and functional.

### Step 3.3: Modal ↔ Backend Integration

| Task | Details |
|------|---------|
| Wire session start | On modal open → `POST /api/session/start` → display AI opening message |
| Wire message exchange | On send → `POST /api/session/{id}/message` → display AI response |
| Handle classification response | When `intent_classified=true`, transition to offer UI |
| Wire resolve | On ACCEPT/DECLINE → `POST /api/session/{id}/resolve` → show confirmation |
| Handle errors | Network errors, 4xx, 5xx → display error state |
| Handle session expiry | If 15 min elapsed, show "Session expired" with option to restart |
| Verify: Full flow in browser | Start → chat → classify → accept → confirmation |

**Deliverable:** Modal communicates with backend end-to-end.

### Step 3.4: Embeddable JavaScript Snippet

| Task | Details |
|------|---------|
| Create `src/lib/embed.ts` | Entry point for the embeddable snippet |
| Implement `window.ChurnRescue.init()` | Accepts `{ apiKey, cancelSelector, stripeCustomerId, tier, lastActive, ... }` |
| Attach click listener to cancel selector | `document.querySelector(selector).addEventListener('click', ...)` |
| Create iframe on click | Points to our Next.js modal page, passes config via `postMessage` |
| Implement `postMessage` protocol | Snippet ↔ iframe communication for init data and close events |
| Style iframe container | Full-screen overlay, centered iframe, backdrop blur |
| Close on ESC key | Keyboard accessibility |
| Close on backdrop click | Outside modal click closes |
| Build to `public/churn-rescue.min.js` | Webpack/esbuild bundle, < 15 KB gzipped |
| Verify: Install on test HTML page | Snippet intercepts button, opens modal, full flow works |

**Deliverable:** Embeddable snippet works on a third-party HTML page.

### Step 3.5: CORS & Security Hardening

| Task | Details |
|------|---------|
| Configure FastAPI CORS | Allowlist from tenant's `allowed_origins` |
| Validate `X-Api-Key` matches origin | Prevent key theft across domains |
| Set iframe `sandbox` attributes | `allow-scripts allow-same-origin allow-forms` |
| CSP headers on modal page | Restrict to our API domain only |
| Verify: Cross-origin request from allowed domain | 200 OK |
| Verify: Cross-origin request from disallowed domain | 403 Forbidden |

**Deliverable:** CORS and security hardened for multi-tenant embed.

---

### 🔒 Phase 3 Verification Checkpoint (Final MVP Gate)

> [!IMPORTANT]
> **All items below must pass before declaring MVP complete.**

| # | Verification | Method | Expected Result |
|---|-------------|--------|-----------------|
| 1 | Snippet loads on external page | Add `<script>` to test HTML | No console errors, `window.ChurnRescue` defined |
| 2 | Cancel button intercepted | Click the cancel button | Native navigation prevented, modal opens |
| 3 | Telemetry passed correctly | Check `POST /api/session/start` payload | All backend variables present |
| 4 | AI opening message displayed | Modal shows first AI message | Contextual to telemetry data |
| 5 | User can type and send | Type a message, click send | Message appears in chat, AI responds |
| 6 | Intent classification | Complete 1-3 exchanges | Offer displayed (Pause/Discount/Cancel) |
| 7 | Accept offer | Click ACCEPT | Stripe action executed, confirmation shown |
| 8 | Decline offer | Click DECLINE | Subscription cancelled at period end, confirmation shown |
| 9 | Modal closes | After confirmation | Auto-closes after 3 seconds |
| 10 | Mobile responsive | Open on 375px wide viewport | Modal usable, text readable |
| 11 | ESC to close | Press ESC during chat | Modal closes, session marked EXPIRED |
| 12 | CORS enforcement | Request from unauthorized origin | 403 Forbidden |
| 13 | Bundle size | Check `churn-rescue.min.js` | < 15 KB gzipped |
| 14 | No CSS conflicts | Snippet on a Bootstrap site | No style leakage in either direction |
| 15 | Full end-to-end | External page → cancel → chat → classify → pause → confirm | Complete flow, Stripe reflects change |

**Gate decision:** Engineer + stakeholder walk through all 15 checks. All must pass ✅.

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
