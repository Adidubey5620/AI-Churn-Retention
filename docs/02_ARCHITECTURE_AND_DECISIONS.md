# 02 — Architecture & Technical Decisions

> **Product:** Churn-Rescue MVP
> **Version:** 1.1 (Corrections: fallback logic, inactive threshold, pause cap)
> **Last Updated:** 2026-11-30

---

## 1. System Architecture Overview

```
┌───────────────────────────────────────────────────────────────────────┐
│                     FOUNDER'S WEBSITE (Browser)                      │
│                                                                       │
│  ┌─────────────────────────────────────────────────────────┐         │
│  │  churn-rescue.min.js (Embeddable Snippet)               │         │
│  │  - Intercepts cancel button click                       │         │
│  │  - Renders iframe modal                                 │         │
│  │  - Passes telemetry via window.ChurnRescue.init()       │         │
│  └────────────────────────┬────────────────────────────────┘         │
│                           │ postMessage                               │
│  ┌────────────────────────▼────────────────────────────────┐         │
│  │  Next.js Chat Modal (served from our domain, in iframe) │         │
│  │  - Dark-mode conversational UI                          │         │
│  │  - Sends/receives messages via REST                     │         │
│  │  - Displays offers and confirmation                     │         │
│  └────────────────────────┬────────────────────────────────┘         │
└───────────────────────────┼───────────────────────────────────────────┘
                            │ HTTPS (REST API)
                            │ X-Api-Key header
┌───────────────────────────▼───────────────────────────────────────────┐
│                        FastAPI Backend                                │
│                                                                       │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────────┐       │
│  │ Session API   │  │ Gemini       │  │ Stripe Execution     │       │
│  │ /api/session/ │──│ Service      │──│ Engine               │       │
│  │              │  │ (Prompt +    │  │ (Pause/Discount/     │       │
│  │              │  │  Classify)   │  │  Cancel)             │       │
│  └──────┬───────┘  └──────┬───────┘  └──────────┬───────────┘       │
│         │                 │                      │                    │
│  ┌──────▼─────────────────▼──────────────────────▼───────────┐       │
│  │                   Neon PostgreSQL + pgvector               │       │
│  │  Tables: tenants, churn_sessions, session_messages         │       │
│  └───────────────────────────────────────────────────────────┘       │
└───────────────────────────────────────────────────────────────────────┘
                            │                      │
                   ┌────────▼────────┐    ┌────────▼────────┐
                   │  Google Gemini  │    │   Stripe API    │
                   │  (AI/LLM)      │    │   (Billing)     │
                   └─────────────────┘    └─────────────────┘
```

---

## 2. API Contract — JSON Payload Schemas

### ADR-01: REST over WebSocket

**Decision:** Use REST for all modal ↔ backend communication.
**Rationale:** Max 5 exchanges per session. WebSocket overhead is not justified. REST simplifies deployment, CORS, and debugging. Revisit in V2 if real-time typing indicators are needed.

---

### 2.1 `POST /api/session/start` — Create Churn Session

**Request:**

```json
{
  "stripe_customer_id": "cus_abc123XYZ",
  "subscription_tier": "pro",
  "last_active_date": "2026-10-01",
  "monthly_spend_usd": 49.00,
  "custom_context": {
    "seats": "5",
    "company_name": "Acme Corp"
  }
}
```

**Pydantic Schema (Backend):**

```python
class SessionStartRequest(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True)

    stripe_customer_id: str = Field(..., pattern=r"^cus_[a-zA-Z0-9]{14,}$")
    subscription_tier: str = Field(..., min_length=1, max_length=50)
    last_active_date: date
    monthly_spend_usd: float = Field(..., ge=0, le=100000)
    custom_context: dict[str, str] | None = Field(default=None)

    @field_validator("custom_context")
    @classmethod
    def limit_custom_context(cls, v: dict[str, str] | None) -> dict[str, str] | None:
        if v and len(v) > 10:
            raise ValueError("custom_context limited to 10 key-value pairs")
        return v
```

**TypeScript Schema (Frontend):**

```typescript
interface SessionStartPayload {
  stripe_customer_id: string;      // must match /^cus_[a-zA-Z0-9]{14,}$/
  subscription_tier: string;
  last_active_date: string;        // ISO 8601 date (YYYY-MM-DD)
  monthly_spend_usd: number;
  custom_context?: Record<string, string>;
}
```

**Response (200 OK):**

```json
{
  "session_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "ai_message": "Hey there — I see you've been with us on the Pro plan. Before we process anything, I'm curious: has something changed recently, or is there a specific feature gap that's pushing you to look elsewhere?",
  "session_status": "ACTIVE",
  "exchange_count": 0,
  "max_exchanges": 5
}
```

**Pydantic Schema:**

```python
class SessionStartResponse(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True)

    session_id: UUID
    ai_message: str
    session_status: Literal["ACTIVE"]
    exchange_count: int = 0
    max_exchanges: int = 5
```

---

### 2.2 `POST /api/session/{session_id}/message` — Send User Message

**Request:**

```json
{
  "user_message": "Honestly, I'm just not using it right now. Having a baby and taking time off for a few months."
}
```

**Pydantic Schema:**

```python
class UserMessageRequest(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True)

    user_message: str = Field(..., min_length=1, max_length=2000)
```

**Response (200 OK) — Follow-up needed:**

```json
{
  "session_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "ai_message": "Congratulations! That makes total sense. Would it help if we paused your subscription for a few months so you can pick right back up when you're ready?",
  "intent_classified": false,
  "session_status": "ACTIVE",
  "exchange_count": 1
}
```

**Response (200 OK) — Intent classified:**

```json
{
  "session_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "ai_message": "Totally understand! I can pause your Pro plan for 3 months — no charge during that time, and your data stays exactly as you left it. Want me to go ahead?",
  "intent_classified": true,
  "classification": {
    "intent": "OFFER_PAUSE",
    "confidence": 0.94,
    "churn_reason_summary": "User is taking parental leave and will return in approximately 3 months.",
    "suggested_action": {
      "type": "pause",
      "pause_duration_months": 3,
      "discount_percent": null,
      "discount_duration_months": null
    }
  },
  "session_status": "PENDING_USER_DECISION",
  "exchange_count": 2
}
```

**Pydantic Schema:**

```python
class SuggestedAction(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True)

    type: Literal["pause", "discount", "cancel"]
    pause_duration_months: int | None = Field(default=None, ge=1, le=3)   # max 3 months
    discount_percent: int | None = Field(default=None, ge=5, le=50)
    discount_duration_months: int | None = Field(default=None, ge=1, le=6)

class IntentClassification(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True)

    intent: ChurnIntent
    confidence: float = Field(..., ge=0.0, le=1.0)
    churn_reason_summary: str = Field(..., max_length=500)
    suggested_action: SuggestedAction

class MessageResponse(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True)

    session_id: UUID
    ai_message: str
    intent_classified: bool
    classification: IntentClassification | None = None
    session_status: Literal["ACTIVE", "PENDING_USER_DECISION", "COMPLETED", "EXPIRED"]
    exchange_count: int
```

---

### 2.3 `POST /api/session/{session_id}/resolve` — Accept or Decline Offer

**Request:**

```json
{
  "user_decision": "ACCEPT"
}
```

**Pydantic Schema:**

```python
class ResolveRequest(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True)

    user_decision: Literal["ACCEPT", "DECLINE"]
```

**Response (200 OK):**

```json
{
  "session_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "outcome": "PAUSED",
  "stripe_action_taken": "pause_collection",
  "stripe_subscription_id": "sub_1234567890",
  "confirmation_message": "Done! Your Pro plan is paused for 3 months. We'll send you a heads-up email before it resumes. Welcome back anytime!",
  "session_status": "COMPLETED"
}
```

**Pydantic Schema:**

```python
class ResolveResponse(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True)

    session_id: UUID
    outcome: Literal["PAUSED", "DISCOUNTED", "CANCELLED"]
    stripe_action_taken: str
    stripe_subscription_id: str = Field(..., pattern=r"^sub_[a-zA-Z0-9]+$")
    confirmation_message: str
    session_status: Literal["COMPLETED"]
```

---

## 3. Gemini Structured Prompt & Classification Schema

### ADR-02: Structured Output over Free-Text Parsing

**Decision:** Use Gemini's `response_schema` parameter for intent classification instead of parsing free-text LLM output.
**Rationale:** Guarantees valid JSON conforming to our schema. Eliminates regex/JSON parsing errors. Reduces post-processing code.

### 3.1 System Prompt Template

```text
You are a churn-prevention specialist for a B2B SaaS product. Your job is to
understand why a subscriber wants to cancel and classify their intent into one
of three categories so the system can take the appropriate billing action.

## Subscriber Context (injected per-session)
- Stripe Customer ID: {stripe_customer_id}
- Subscription Tier: {subscription_tier}
- Monthly Spend: ${monthly_spend_usd}
- Last Active Date: {last_active_date}
- Days Since Last Active: {days_inactive}
- Custom Context: {custom_context}

## Rules
1. Be empathetic, concise, and human. No corporate jargon.
2. Ask a maximum of 2 follow-up questions before classifying.
3. Your opening question MUST be contextual:
   - If days_inactive > 14: Ask about onboarding difficulty or whether they
     found time to set things up. (14 days of zero logins is the B2B ghosting signal.)
   - If days_inactive <= 7: Ask what competitor or alternative they are
     considering, or what feature is missing.
   - If 7 < days_inactive <= 14: Ask generally what changed or what got in the way.
4. HARD RULE: If days_inactive > 14, you MUST NOT classify as OFFER_DISCOUNT.
   Inactive users get OFFER_PAUSE or PROCESS_CANCEL only.
5. OFFER_DISCOUNT is only for active users who cite price as the primary reason.
6. When you have enough information to classify, respond with a natural-language
   offer AND the structured classification JSON.
7. Discount caps: max 30% off, max 3 months duration.
8. Pause caps: max 3 months.
```

### 3.2 Gemini Response Schema (for `response_schema` parameter)

```json
{
  "type": "object",
  "properties": {
    "ai_message": {
      "type": "string",
      "description": "The natural-language response to show the user in the chat."
    },
    "ready_to_classify": {
      "type": "boolean",
      "description": "True if the AI has enough information to classify intent."
    },
    "classification": {
      "type": "object",
      "nullable": true,
      "description": "Only present when ready_to_classify is true.",
      "properties": {
        "intent": {
          "type": "string",
          "enum": ["OFFER_PAUSE", "OFFER_DISCOUNT", "PROCESS_CANCEL"]
        },
        "confidence": {
          "type": "number",
          "minimum": 0.0,
          "maximum": 1.0
        },
        "churn_reason_summary": {
          "type": "string",
          "description": "A 1-2 sentence summary of why the user wants to cancel."
        },
        "suggested_action": {
          "type": "object",
          "properties": {
            "type": {
              "type": "string",
              "enum": ["pause", "discount", "cancel"]
            },
            "pause_duration_months": {
              "type": "integer",
              "nullable": true,
              "minimum": 1,
              "maximum": 3
            },
            "discount_percent": {
              "type": "integer",
              "nullable": true,
              "minimum": 5,
              "maximum": 50
            },
            "discount_duration_months": {
              "type": "integer",
              "nullable": true,
              "minimum": 1,
              "maximum": 6
            }
          },
          "required": ["type"]
        }
      },
      "required": ["intent", "confidence", "churn_reason_summary", "suggested_action"]
    }
  },
  "required": ["ai_message", "ready_to_classify"]
}
```

### 3.3 Conversation History Management

Each Gemini call includes the full conversation history for the session (max 5 exchanges = ~10 messages). Format:

```python
messages = [
    {"role": "user", "parts": [{"text": system_prompt}]},      # System context
    {"role": "model", "parts": [{"text": opening_message}]},    # AI opening
    {"role": "user", "parts": [{"text": user_msg_1}]},          # User reply
    {"role": "model", "parts": [{"text": ai_msg_2}]},           # AI follow-up
    # ... up to 5 exchanges
]
```

---

## 4. FastAPI-to-Stripe Execution Logic

### ADR-03: Synchronous Stripe Execution (No Queue)

**Decision:** Execute Stripe actions synchronously within the `/api/session/{id}/resolve` request.
**Rationale:** V1 handles < 100 concurrent sessions. Stripe API p99 is < 2s. Adding a job queue (Celery/Redis) is premature. If Stripe fails, we retry once inline and then log for manual recovery.

### 4.1 Execution Matrix

| AI Intent         | User Decision | Stripe API Call                                        | Fallback (after 1 retry)                                         |
| ----------------- | ------------- | ------------------------------------------------------ | ---------------------------------------------------------------- |
| `OFFER_PAUSE`     | `ACCEPT`      | `stripe.Subscription.modify(pause_collection={...})`   | Execute `cancel_at_period_end=True` + log `STRIPE_ERROR`         |
| `OFFER_PAUSE`     | `DECLINE`     | `stripe.Subscription.cancel(at_period_end=True)`       | Execute `cancel_at_period_end=True` + log `STRIPE_ERROR`         |
| `OFFER_DISCOUNT`  | `ACCEPT`      | `stripe.Coupon.create()` → `stripe.Subscription.modify(coupon=...)` | Execute `cancel_at_period_end=True` + log `STRIPE_ERROR` |
| `OFFER_DISCOUNT`  | `DECLINE`     | `stripe.Subscription.cancel(at_period_end=True)`       | Execute `cancel_at_period_end=True` + log `STRIPE_ERROR`         |
| `PROCESS_CANCEL`  | (auto)        | `stripe.Subscription.cancel(at_period_end=True)`       | Log `STRIPE_ERROR`; alert founder for manual follow-up           |

> [!CAUTION]
> **Compliance Requirement:** When a user has accepted a cancel flow (or declined a retention offer), failing to execute that cancellation creates a chargeback and compliance liability. The fallback cancel for failed pause/discount operations is mandatory — it is not optional. The exception is `PROCESS_CANCEL` itself failing, where we cannot safely re-cancel; that case must be escalated to the founder for manual resolution.

### 4.2 Stripe Pause Collection Implementation

```python
async def execute_pause(
    stripe_subscription_id: str,
    duration_months: int,
) -> stripe.Subscription:
    """Pause billing collection for N months."""
    resume_date = datetime.utcnow() + timedelta(days=duration_months * 30)

    return stripe.Subscription.modify(
        stripe_subscription_id,
        pause_collection={
            "behavior": "void",                    # Don't invoice during pause
            "resumes_at": int(resume_date.timestamp()),
        },
    )
```

### 4.3 Stripe Discount Implementation

```python
async def execute_discount(
    stripe_subscription_id: str,
    percent_off: int,
    duration_months: int,
) -> stripe.Subscription:
    """Apply a temporary discount coupon."""
    coupon = stripe.Coupon.create(
        percent_off=percent_off,
        duration="repeating",
        duration_in_months=duration_months,
        name=f"Churn-Rescue {percent_off}% off for {duration_months}mo",
    )

    return stripe.Subscription.modify(
        stripe_subscription_id,
        coupon=coupon.id,
    )
```

### 4.4 Stripe Cancel Implementation

```python
async def execute_cancel(
    stripe_subscription_id: str,
) -> stripe.Subscription:
    """Cancel at end of current billing period."""
    return stripe.Subscription.modify(
        stripe_subscription_id,
        cancel_at_period_end=True,
    )
```

### 4.5 Fallback & Error Handling Strategy

```
┌─────────────────────────────────────┐
│       Stripe API Call Attempt       │
└──────────────┬──────────────────────┘
               │
        ┌──────▼──────┐
        │  Success?   │
        └──┬──────┬───┘
       Yes │      │ No
           │      │
    ┌──────▼──┐   │
    │ Update  │   │
    │ session │   ├─── Is it a rate limit (429) or
    │ COMPLETED│   │   server error (5xx)?
    │ Return  │   │
    │ success │   ├── Yes ──▶ Wait 2s, retry ONCE
    └─────────┘   │          │
                  │     ┌────▼─────┐
                  │     │ Retry    │
                  │     │ Success? │
                  │     └──┬───┬──┘
                  │    Yes │   │ No
                  │        │   │
                  │  ┌─────▼─┐ │
                  │  │Return │ │
                  │  │success│ │
                  │  └───────┘ │
                  │            ▼
                  │   ┌──────────────────────────────────┐
                  │   │ TERMINAL FAILURE — All Retries   │
                  │   │ Exhausted                        │
                  │   │                                  │
                  │   │ 1. Log full Stripe error to DB   │
                  │   │    (error_code, message,         │
                  │   │     timestamp, session_id)       │
                  │   │                                  │
                  │   │ 2. ATTEMPT FALLBACK CANCEL:      │
                  │   │    stripe.Subscription.modify(   │
                  │   │      cancel_at_period_end=True)  │
                  │   │                                  │
                  │   │    If original action WAS cancel:│
                  │   │    skip — cannot re-cancel.      │
                  │   │    Log STRIPE_ERROR, alert founder│
                  │   │                                  │
                  │   │ 3. Set session outcome =         │
                  │   │    STRIPE_ERROR                  │
                  │   │                                  │
                  │   │ 4. Return user-facing message:   │
                  │   │    "Your subscription has been   │
                  │   │     cancelled. We've also logged │
                  │   │     a note for our team to       │
                  │   │     follow up."                  │
                  └───└──────────────────────────────────┘
```

> [!CAUTION]
> **Compliance Rule (REVISED):** When a user accepts a retention offer (pause/discount) and the Stripe API call fails after retries, we MUST execute a fallback `cancel_at_period_end` to avoid trapping the user in a paid subscription against their stated intent. This prevents chargebacks. The fallback cancel must also be logged as `STRIPE_ERROR` so the founder can review the failed retention attempt. Never leave a user who intended to cancel in an active, billing subscription state.

### 4.6 Stripe Subscription ID Resolution

The frontend sends `stripe_customer_id`. We need the `subscription_id` for mutations.

```python
async def resolve_subscription_id(stripe_customer_id: str) -> str:
    """Fetch the active subscription for a customer.

    Assumes one active subscription per customer (B2B SaaS standard).
    If multiple exist, use the one with the highest MRR.
    """
    subscriptions = stripe.Subscription.list(
        customer=stripe_customer_id,
        status="active",
        limit=5,
    )

    if not subscriptions.data:
        raise NoActiveSubscriptionError(stripe_customer_id)

    if len(subscriptions.data) == 1:
        return subscriptions.data[0].id

    # Multiple subscriptions: pick highest MRR
    return max(
        subscriptions.data,
        key=lambda s: s.plan.amount * s.quantity
    ).id
```

---

## 5. Database Schema (Neon PostgreSQL)

### 5.1 Core Tables

```sql
-- Enable pgvector (reserved for V2 similarity search)
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- Tenant: the SaaS founder who installs Churn-Rescue
CREATE TABLE tenants (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    company_name    VARCHAR(255) NOT NULL,
    api_key_hash    VARCHAR(255) NOT NULL,       -- bcrypt hash
    allowed_origins TEXT[] NOT NULL DEFAULT '{}', -- CORS allowlist
    stripe_connect  BOOLEAN NOT NULL DEFAULT false,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX idx_tenants_api_key_hash ON tenants(api_key_hash);

-- Churn Session: one cancellation interception event
CREATE TABLE churn_sessions (
    id                      UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id               UUID NOT NULL REFERENCES tenants(id),
    stripe_customer_id      VARCHAR(255) NOT NULL,
    stripe_subscription_id  VARCHAR(255),          -- resolved during session
    subscription_tier       VARCHAR(50) NOT NULL,
    last_active_date        DATE NOT NULL,
    monthly_spend_usd       NUMERIC(10, 2) NOT NULL,
    days_inactive           INTEGER NOT NULL,
    custom_context          JSONB DEFAULT '{}',

    -- AI classification
    intent                  VARCHAR(20),            -- OFFER_PAUSE | OFFER_DISCOUNT | PROCESS_CANCEL
    confidence              NUMERIC(3, 2),
    churn_reason_summary    TEXT,

    -- Outcome
    user_decision           VARCHAR(10),            -- ACCEPT | DECLINE
    outcome                 VARCHAR(20),            -- PAUSED | DISCOUNTED | CANCELLED | STRIPE_ERROR
    stripe_action_taken     VARCHAR(50),
    stripe_error_log        JSONB,

    -- Status
    status                  VARCHAR(25) NOT NULL DEFAULT 'ACTIVE',
    exchange_count          INTEGER NOT NULL DEFAULT 0,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at              TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '15 minutes')
);

CREATE INDEX idx_sessions_tenant ON churn_sessions(tenant_id);
CREATE INDEX idx_sessions_status ON churn_sessions(status);
CREATE INDEX idx_sessions_stripe_customer ON churn_sessions(stripe_customer_id);

-- Session Messages: conversation history
CREATE TABLE session_messages (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    session_id      UUID NOT NULL REFERENCES churn_sessions(id) ON DELETE CASCADE,
    role            VARCHAR(10) NOT NULL,         -- 'user' | 'assistant'
    content         TEXT NOT NULL,
    gemini_raw      JSONB,                        -- raw Gemini response (for debugging)
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_messages_session ON session_messages(session_id);
```

---

## 6. Architectural Decision Records (Summary)

| ADR   | Decision                               | Status   |
| ----- | -------------------------------------- | -------- |
| ADR-01| REST over WebSocket for modal ↔ backend | Accepted |
| ADR-02| Gemini structured output over free-text parsing | Accepted |
| ADR-03| Synchronous Stripe execution (no job queue) | Accepted |
| ADR-04| iframe isolation for embed snippet      | Accepted |
| ADR-05| Tenant API key auth (not OAuth/JWT)     | Accepted |
| ADR-06| Session-scoped Gemini context (no cross-session memory) | Accepted |

### ADR-04: iframe Isolation for Embed Snippet

**Decision:** The chat modal runs inside an iframe pointed at our Next.js domain, not injected directly into the host page's DOM.
**Rationale:** Complete CSS/JS isolation. No conflicts with the founder's existing styles, frameworks, or event handlers. The snippet only manages the iframe lifecycle and `postMessage` communication.

### ADR-05: Tenant API Key Auth

**Decision:** Use simple API key authentication (hashed, stored in DB) over OAuth2 or JWT.
**Rationale:** V1 has no user accounts — founders get one API key per tenant. The key is passed via `X-Api-Key` header. This is the simplest auth model that meets our security requirements.

### ADR-06: No Cross-Session Memory

**Decision:** Each cancellation attempt starts a fresh session. No memory of previous cancellation attempts.
**Rationale:** Simplifies data model, avoids GDPR/privacy complexity of storing user conversation history across sessions. V2 may add "this user attempted to cancel before" context.
