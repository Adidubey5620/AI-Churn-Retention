# Churn-Rescue

**AI-Powered B2B SaaS Churn-Prevention Widget & Automated Stripe Execution Engine**

Churn-Rescue intercepts subscription cancellations in real time using an iframe-isolated embeddable modal. Instead of showing static exit-survey radio buttons or giving away blanket discounts to inactive accounts, it captures open-text cancellation feedback, classifies the subscriber's underlying reason against live usage telemetry and strict per-tenant offer policies, and executes the matching Stripe retention action (or a compliance-safe end-of-period cancellation).

---

## Core Thesis & Key Capabilities

Static cancellation flows suffer from two problems: subscribers click arbitrary radio options just to leave, and blanket discount coupons delay churn for inactive users at the expense of margin. Churn-Rescue addresses both through five architectural layers:

- **Embeddable JS Interception Layer (`churn-rescue.min.js`):** A dependency-free vanilla TypeScript snippet built via `esbuild` that binds to a host site's cancel trigger, pre-warms a hidden `/embed` iframe on `init()`, and coordinates telemetry and session lifecycle via origin-validated `postMessage`.
- **Zero-Latency Deterministic Turn-1 Open:** `POST /api/session/start` generates the opening prompt deterministically in Python (`telemetry.build_opening_message`), mirrored identically in the frontend (`opening-message.ts`) using UTC calendar-day math—avoiding LLM latency when the modal opens and deferring Gemini calls until the subscriber replies.
- **Decoupled Reason Classification + Deterministic Policy Router:**
  - Every tenant configures an explicit `offer_policy` (`JSONB`) specifying `allowed_intents`, `allow_alternative_offer`, and numeric ceilings for pause duration, discount percentage/months, and trial extension days.
  - Gemini classifies the subscriber's factual `churn_reason` (`TEMPORARY_BREAK`, `LOW_USAGE`, `PRICE_OBJECTION`, `SETUP_BLOCKER`, `HARD_CANCEL`, or `AMBIGUOUS`) using a dynamic `response_schema` constrained to that tenant's enabled offers.
  - A deterministic Python router (`route_policy_offers`) enforces a `0.75` confidence ambiguity gate, prohibits `OFFER_DISCOUNT` when `days_inactive > 14`, overrides Lite-tier pricing and onboarding URLs from PostgreSQL `Tenant` records, caps concession numbers, supports bounded choice (`1` primary offer + up to `1` optional `alternative_offer`), and rewrites subscriber-facing copy if an offer is adjusted.
- **Stripe Python SDK v17 Async Billing Engine & Compliance Fallback:**
  - Resolves the customer's highest-MRR `active` or `trialing` Stripe subscription.
  - Executes Pause Collection (`behavior="void"`), repeating coupons (`discounts=[{"coupon": ...}]`), zero-proration Lite-tier switches (`OFFER_DOWNSELL`), trial extensions (`OFFER_TRIAL_EXTENSION`), or `cancel_at_period_end=True` cancellations.
  - Retries retryable `429`/`5xx` Stripe failures once after a `2s` delay; if a retention offer still fails, automatically falls back to `cancel_at_period_end=True` and logs `STRIPE_ERROR` so a subscriber who entered the cancel flow is never trapped on an active subscription.
- **Interactive 4-Persona Playground (`/`):** The Next.js homepage embeds the live `<ChurnModal>` alongside 4 subscriber presets (`Finished Project`, `Wasted Tokens`, `Price Objection`, `Trial Setup Blocker`) and an Engine Inspector powered by server-only `/api/demo/*` proxy routes that keep tenant credentials off the browser and simulate Stripe execution without mutating live customers.

---

## System Architecture

```mermaid
flowchart LR
    Host["Host SaaS App + churn-rescue.min.js"] -->|"postMessage (telemetry)"| Modal["Next.js /embed Modal"]
    DemoUI["Next.js / Interactive Playground"] -->|"/api/demo/* (server proxy)"| FastAPI["FastAPI Backend"]
    Modal -->|"HTTPS + X-Api-Key + Origin"| FastAPI
    FastAPI -->|"SQLAlchemy Async"| Neon["Neon PostgreSQL (tenants, churn_sessions, session_messages)"]
    FastAPI -->|"Dynamic response_schema"| Gemini["Google Gemini API"]
    FastAPI -->|"Deterministic Policy Router"| FastAPI
    FastAPI -->|"Stripe SDK v17 Async"| Stripe["Stripe API"]
    Stripe -->|"POST /api/webhook/stripe"| FastAPI
```

### Request Lifecycle

1. **Pre-warm (`window.ChurnRescue.init`):** Mounts a hidden `<iframe src="${modalOrigin}/embed">` (`visibility: hidden`, `aria-hidden="true"`) with zero query parameters—no database session is created until the modal actually opens.
2. **Intercept (`open()`):** Shows the modal, renders the matching Turn-1 greeting optimistically on the client, and calls `POST /api/session/start` in the background.
3. **Conversation (`POST /api/session/{session_id}/message`):** Stores the subscriber's message (truncated to 2,000 characters), passes telemetry + conversation history (up to `5` exchanges) to Gemini, runs deterministic policy routing & truth overrides, and persists sanitized classification JSON into `session_messages.gemini_raw`.
4. **Resolution or Dismissal:**
   - **Accept / Decline (`POST /api/session/{session_id}/resolve`):** Validates `selected_intent` against both the session's stored offers and `tenant.offer_policy`, executes the Stripe v17 billing mutation (with retry + fallback cancellation), and updates session status.
   - **Dismissal (`POST /api/session/{session_id}/expire`):** Marks `ACTIVE` or `PENDING_USER_DECISION` sessions as `EXPIRED` when closed via backdrop, close button, or `Escape`.

---

## Tech Stack

| Layer | Technology | Notes |
| --- | --- | --- |
| **Frontend Framework** | Next.js `16.5`, React `19`, TypeScript `5` | App Router, strict TypeScript (`noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`) |
| **UI & Styling** | Tailwind CSS `4`, shadcn/ui, Radix UI, Lucide React | Matte `#0a0a0a` isolated embed modal + Light-Shell `#fafafa` homepage |
| **Embed Bundle** | `esbuild` (`churn-rescue.min.js`) | Dependency-free IIFE targeting ES2020 |
| **Client Validation** | Zod `4` | Runtime boundary schemas mirroring FastAPI Pydantic contracts |
| **Frontend Pkg Manager** | `pnpm` | Locked via `frontend/pnpm-lock.yaml` |
| **Backend Framework** | FastAPI `>=0.165`, Python `>=3.13`, Uvicorn | Async route handlers, structured JSON logging (`structlog`), `slowapi` rate limiting |
| **ORM & Migrations** | SQLAlchemy `2.x` (`asyncio`), `asyncpg`, Alembic | Native async Neon pooling (`pool_pre_ping=True`, `pool_recycle=300`) |
| **Backend Validation** | Pydantic `v2` (`strict=True, frozen=True`), `pydantic-settings` | Strict typed request/response & per-tenant policy models |
| **Database** | PostgreSQL (`pgvector` extension enabled) on Neon | Tenant config, `offer_policy` JSONB, sessions, message transcripts |
| **AI / LLM** | Google Gemini (`google-genai`) | `gemini-3.5-flash-lite` primary with `gemini-3.5-flash` fallback via structured `response_schema` |
| **Payments** | Stripe Python SDK `>=17.1.0` | Async Subscription & Coupon APIs + webhook signature verification |
| **Backend Pkg Manager** | `uv` | Native `pyproject.toml` (`package = false`) + `uv.lock` |
| **Backend Tests** | `pytest`, `pytest-asyncio`, `httpx` (`ASGITransport`) | Automated test suite across Stripe engine, CORS, offers, and multi-tenant policy routing |

---

## Project Structure

```text
ai_churn_retention/
├── README.md
├── .gitignore
├── backend/
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/
│   │       ├── 0001_initial.py                           # pgvector/uuid-ossp extensions + base tables
│   │       ├── 0002_phase4a_tenant_offers_and_sub_status.py  # Lite tier, onboarding URL, trial cap, sub status
│   │       └── 0003_phase4a4_tenant_offer_policy.py      # tenants.offer_policy JSONB column
│   ├── alembic.ini
│   ├── pyproject.toml                                    # Native uv configuration
│   ├── uv.lock
│   ├── seed_dev.py                                       # Development tenant seeder
│   ├── app/
│   │   ├── main.py                                       # FastAPI app factory, CORS, slowapi, structlog
│   │   ├── config.py                                     # Pydantic Settings (.env loader)
│   │   ├── database.py                                   # Async SQLAlchemy engine & get_db dependency
│   │   ├── api/
│   │   │   ├── health.py                                 # GET /api/health
│   │   │   ├── session.py                                # /api/session/{start,message,resolve,expire}
│   │   │   └── webhook.py                                # POST /api/webhook/stripe
│   │   ├── models/
│   │   │   ├── tenant.py                                 # Tenant ORM (keys, origins, Lite config, offer_policy)
│   │   │   └── session.py                                # ChurnSession & SessionMessage ORMs
│   │   ├── schemas/
│   │   │   ├── intent.py                                 # ChurnIntent & ChurnReason StrEnums
│   │   │   ├── policy.py                                 # Pause/Discount/TrialExtension/TenantOfferPolicy
│   │   │   └── session.py                                # Request/response Pydantic v2 models
│   │   ├── services/
│   │   │   ├── telemetry.py                              # UTC inactivity math & deterministic Turn-1 builder
│   │   │   ├── gemini.py                                 # Dynamic schema/prompt, reason classifier & router
│   │   │   └── stripe_engine.py                          # Async Stripe v17 billing mutations & fallback
│   │   └── utils/
│   │       ├── security.py                               # bcrypt API key verification & origin checks
│   │       └── errors.py                                 # Structured JSON HTTP & validation handlers
│   └── tests/
│       ├── test_phase2_stripe.py
│       ├── test_phase3_cors.py
│       ├── test_phase4a_offers.py
│       └── test_phase4a4_policy.py
└── frontend/
    ├── package.json
    ├── pnpm-lock.yaml
    ├── tsconfig.json
    ├── .env.example
    ├── public/
    │   ├── churn-rescue.min.js                           # Built embed script (generated by build:embed)
    │   └── test-host.html                                # Simulated host SaaS billing page for QA
    └── src/
        ├── app/
        │   ├── page.tsx                                  # Light-shell landing page & interactive playground
        │   ├── embed/page.tsx                            # Isolated dark-mode modal iframe route
        │   └── api/demo/{start,message,resolve,expire}/route.ts
        ├── components/
        │   ├── ChurnModal/{ChurnModal.tsx,OfferCard.tsx,index.ts}
        │   ├── Playground/{PlaygroundSection.tsx,CodeSnippetCard.tsx,personas.ts}
        │   └── ui/                                       # shadcn/ui primitives
        ├── lib/
        │   ├── api-client.ts                             # Typed fetch wrapper (embed + playground transports)
        │   ├── demo-proxy.ts                             # Server-only FastAPI proxy helper
        │   ├── embed.ts                                  # Vanilla TS source compiled to churn-rescue.min.js
        │   ├── opening-message.ts                        # Client mirror of Turn-1 greeting logic
        │   └── stripe-preview.ts                         # Live Stripe v17 payload preview generator
        └── types/
            └── api.ts                                    # TypeScript types & Zod schemas
```

---

## Local Setup Guide

### Prerequisites

- **Python `>= 3.13`** and **[`uv`](https://docs.astral.sh/uv/)**
- **Node.js `>= 20`** and **[`pnpm`](https://pnpm.io/)**
- A **Neon PostgreSQL** database (`sslmode=require`)
- A **Google Gemini API key**
- **Stripe Sandbox / Test Mode** API keys (`sk_test_...`, `whsec_...`, and optionally a Lite-tier recurring test `price_1...` ID)

---

### 1. Clone the Repository

```bash
git clone <your-repo-url>
cd ai_churn_retention
```

---

### 2. Backend Setup (`backend/`)

1. **Install dependencies with `uv`:**

   ```bash
   cd backend
   uv sync
   ```

2. **Create `backend/.env`:**

   Create `backend/.env` with the required settings from `app/config.py` (and optional `DEV_LITE_PRICE_ID` for `seed_dev.py`):

   ```env
   DATABASE_URL=postgresql+asyncpg://<user>:<password>@<endpoint>.neon.tech/<dbname>?sslmode=require
   GEMINI_API_KEY=<your-gemini-api-key>
   STRIPE_SECRET_KEY=sk_test_<your-stripe-secret-key>
   STRIPE_WEBHOOK_SECRET=whsec_<your-stripe-webhook-secret>
   SESSION_SECRET=<random-hmac-secret>

   # Comma-separated browser origins allowed by FastAPI CORSMiddleware
   CORS_ALLOWED_ORIGINS=http://localhost:3000,http://127.0.0.1:3000,http://localhost:5500,http://127.0.0.1:5500,http://localhost:8000,http://127.0.0.1:8000

   # Optional: Stripe test Price ID for Lite Plan downsell testing in seed_dev.py
   DEV_LITE_PRICE_ID=price_1...
   ```

3. **Run Alembic migrations against Neon:**

   ```bash
   uv run --env-file .env alembic upgrade head
   ```

4. **Seed the development tenant:**

   ```bash
   uv run --env-file .env python seed_dev.py
   ```

   This creates or updates `"Acme Corp (Dev)"` with API key `churn-rescue-dev-key-12345`, allowed local origins, Lite Plan configuration, onboarding URL, and a default `offer_policy`.

5. **Start FastAPI:**

   ```bash
   uv run --env-file .env uvicorn app.main:app --reload
   ```

   - API base URL: `http://127.0.0.1:8000`
   - Swagger UI: `http://127.0.0.1:8000/docs`
   - Health probe: `GET http://127.0.0.1:8000/api/health`

---

### 3. Frontend Setup (`frontend/`)

Open a new terminal in `frontend/`:

1. **Install dependencies with `pnpm`:**

   ```bash
   cd frontend
   pnpm install
   ```

2. **Configure `frontend/.env.local`:**

   ```bash
   cp .env.example .env.local
   ```

   The template contains:

   ```env
   # Client-safe public config (used by /embed and embedded snippet)
   NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000
   NEXT_PUBLIC_STRIPE_PK=pk_test_replace_with_your_stripe_publishable_key

   # Server-only Playground Demo Proxy (NEVER prefix with NEXT_PUBLIC_ — read by /api/demo/* routes only)
   BACKEND_API_URL=http://127.0.0.1:8000
   DEMO_TENANT_API_KEY=churn-rescue-dev-key-12345
   DEMO_ALLOWED_ORIGIN=http://localhost:3000
   ```

3. **Build the embed snippet (recommended before dev/testing host pages) & start Next.js:**

   ```bash
   pnpm run build:embed
   pnpm dev
   ```

   - **Interactive Playground & Homepage:** `http://localhost:3000`
   - **Simulated Host Billing Page (Embed QA):** `http://localhost:3000/test-host.html` (or serve `frontend/public` statically on port `5500` when testing cross-origin embedding)
   - **Standalone Embed Iframe Route:** `http://localhost:3000/embed`

---

## Embedding on a Host SaaS Application

Include `churn-rescue.min.js` on your billing/settings page and initialize it with your subscriber telemetry and cancel button selector:

```html
<button id="cancel-sub-btn">Cancel Subscription</button>
<script src="https://your-churn-rescue-domain.com/churn-rescue.min.js"></script>
<script>
  window.ChurnRescue.init({
    apiKey: "your-tenant-api-key",
    cancelSelector: "#cancel-sub-btn",
    stripeCustomerId: "cus_1234567890",
    tier: "Team Plan",
    subscriptionStatus: "active", // or "trialing"
    lastActive: "2026-11-20",     // YYYY-MM-DD (UTC)
    monthlySpendUsd: 149,
    customContext: {
      usage_note: "Using 18% of monthly token quota"
    },
    modalOrigin: "https://your-churn-rescue-domain.com",
    onClose: function (detail) {
      console.log("Churn-Rescue closed:", detail);
    }
  });
</script>
```

---

## API Overview

### FastAPI Endpoints (`X-Api-Key` + `Origin` Auth on Session Routes)

| Method & Path | Purpose |
| --- | --- |
| `GET /api/health` | Liveness check (`{"status": "ok"}`) |
| `POST /api/session/start` | Computes UTC `days_inactive`, returns policy-aligned deterministic Turn-1 greeting, creates `ChurnSession` |
| `POST /api/session/{session_id}/message` | Appends user message, invokes Gemini with dynamic tenant `response_schema`, runs policy router & overrides |
| `POST /api/session/{session_id}/resolve` | Validates `selected_intent` + `tenant.offer_policy`, executes Stripe v17 billing mutation or fallback cancel |
| `POST /api/session/{session_id}/expire` | Marks active/pending session as `EXPIRED` upon modal dismissal |
| `POST /api/webhook/stripe` | Verifies Stripe webhook signatures via `stripe.Webhook.construct_event` |

### Next.js Demo Proxy Routes (`/` Playground Only)

- `POST /api/demo/start` -> forwards to FastAPI `/api/session/start` with server-side `DEMO_TENANT_API_KEY` and `DEMO_ALLOWED_ORIGIN`
- `POST /api/demo/message` -> forwards to FastAPI `/api/session/{session_id}/message`
- `POST /api/demo/expire` -> forwards to FastAPI `/api/session/{session_id}/expire`
- `POST /api/demo/resolve` -> returns a simulated `ResolveResponse` (`sub_demo1234567890`) and triggers best-effort `/expire` cleanup so public demo usage never modifies live Stripe subscriptions

---

## Security & Reliability Controls

- **Server-Only Credentials:** `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `GEMINI_API_KEY`, `DATABASE_URL`, `SESSION_SECRET`, and `DEMO_TENANT_API_KEY` are never shipped in browser bundles or `NEXT_PUBLIC_*` environment variables.
- **Tenant & Session Isolation:** API keys are stored as `bcrypt` hashes in PostgreSQL; every session query filters by both `ChurnSession.id == session_id` and `ChurnSession.tenant_id == tenant.id` (returning `404` on cross-tenant requests).
- **Origin & Rate Controls:** Tenant `allowed_origins` are validated per request, FastAPI CORS is restricted to configured `CORS_ALLOWED_ORIGINS`, and `slowapi` limits session endpoints to `10/minute` per IP.
- **Anti-Tampering Resolution:** `ResolveRequest.selected_intent` must match an offer actually stored for that session in `session_messages.gemini_raw` and currently permitted under `tenant.offer_policy`, otherwise `/resolve` returns HTTP `400` without calling Stripe.
- **Compliance-Safe Fallback:** If Stripe pause, coupon, downsell, or trial extension execution fails after retry, Churn-Rescue cancels at period end (`cancel_at_period_end=True`) and logs `STRIPE_ERROR`.

---

## Testing & Verification

### Backend Tests (`uv` + `pytest`)

```bash
cd backend
uv run pytest -v
```

Covers Stripe retry/fallback flows (`test_phase2_stripe.py`), CORS/origin & expiration checks (`test_phase3_cors.py`), multi-offer overrides, Lite downsell/trial extension & Turn-1 determinism (`test_phase4a_offers.py`), and per-tenant `offer_policy` isolation & router checks (`test_phase4a4_policy.py`) using mocked Gemini/Stripe clients and in-memory database fixtures.

### Frontend Lint & Production Build (`pnpm`)

```bash
cd frontend
pnpm lint
pnpm build
```

`pnpm build` automatically bundles `src/lib/embed.ts` into `public/churn-rescue.min.js` before compiling Next.js.
