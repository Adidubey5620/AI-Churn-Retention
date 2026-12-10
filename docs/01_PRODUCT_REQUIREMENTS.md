# 01 — Product Requirements Document

> **Product:** Churn-Rescue MVP
> **Version:** 1.2 (Phase 4A Scope Expansion — 5 Intents)
> **Last Updated:** 2026-12-10

---

## 1. Problem Statement

Traditional SaaS cancellation flows use static radio buttons ("Too expensive", "Missing features", "Switching to competitor"). This creates two critical failures:

1. **The Lazy Click Problem:** 70%+ of users click the first option to escape the page as fast as possible, generating poisoned qualitative data for the product team.
2. **The Blanket Discount Problem:** Static flows offer the same 20% coupon to every user — including users who haven't logged in for 30 days (who will churn again next month, costing the founder a wasted discount cycle).

### Core Thesis

> An AI-powered conversational interception layer that forces open-text responses and contextually classifies intent will generate **accurate churn reasons** and **financially optimal retention actions** (pause vs. discount vs. cancel) based on the user's actual behavioral data.

---

## 2. Target User & Personas

### Primary User: The SaaS Founder / Head of Growth

- Runs a B2B SaaS with 100–10,000 subscribers
- Uses Stripe for billing
- Wants to reduce churn without hiring a retention specialist
- Installs our snippet in < 10 minutes

### Secondary User: The Churning Subscriber

- Clicks "Cancel Subscription" on the founder's site
- Encounters our AI chat modal instead of a static form
- Provides their real reason for leaving in natural language
- Receives a contextually appropriate retention offer (or a clean cancellation)

---

## 3. End-to-End User Flow

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        FOUNDER SETUP (ONE-TIME)                         │
├─────────────────────────────────────────────────────────────────────────┤
│ 1. Founder signs up → receives tenant API key                           │
│ 2. Founder installs <script> snippet on their site                      │
│ 3. Snippet is configured with:                                          │
│    - API key (X-Api-Key header)                                         │
│    - CSS selector for their "Cancel" button                             │
│    - Backend variable mapping (stripe_customer_id, tier, last_active)   │
└─────────────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────────────┐
│                     SUBSCRIBER CANCELLATION FLOW                        │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                         │
│  Step 1: INTERCEPTION                                                   │
│  ┌─────────────────────────────────────────────────┐                    │
│  │ Subscriber clicks "Cancel Subscription"          │                   │
│  │ → JS snippet intercepts the click event          │                   │
│  │ → Native navigation is preventDefault()'d        │                   │
│  │ → Dark-mode chat modal slides up                 │                   │
│  └──────────────────────┬──────────────────────────┘                    │
│                         │                                               │
│  Step 2: TELEMETRY INJECTION                                            │
│  ┌──────────────────────▼──────────────────────────┐                    │
│  │ Snippet sends POST /api/session/start with:      │                   │
│  │ {                                                │                   │
│  │   "stripe_customer_id": "cus_abc123",            │                   │
│  │   "subscription_tier": "pro",                    │                   │
│  │   "last_active_date": "2026-10-01",              │                   │
│  │   "monthly_spend_usd": 49.00,                    │                   │
│  │   "custom_context": { "seats": "5" }             │                   │
│  │ }                                                │                   │
│  │ → Backend creates a ChurnSession in Neon         │                   │
│  │ → Gemini generates a contextual opening question │                   │
│  │ → Returns session_id + AI's first message        │                   │
│  └──────────────────────┬──────────────────────────┘                    │
│                         │                                               │
│  Step 3: CONVERSATION (1-3 exchanges max)                               │
│  ┌──────────────────────▼──────────────────────────┐                    │
│  │ User types their reason in the chat modal        │                   │
│  │ → POST /api/session/{id}/message                 │                   │
│  │ → Gemini processes response + telemetry context  │                   │
│  │ → Returns:                                       │                   │
│  │   a) A follow-up question (if intent unclear)    │                   │
│  │   b) A classified intent + retention offer       │                   │
│  └──────────────────────┬──────────────────────────┘                    │
│                         │                                               │
│  Step 4: INTENT CLASSIFICATION                                          │
│  ┌──────────────────────▼──────────────────────────┐                    │
│  │ Gemini outputs structured JSON:                  │                   │
│  │ {                                                │                   │
│  │   "intent": "OFFER_PAUSE",                       │                   │
│  │   "confidence": 0.92,                            │                   │
│  │   "churn_reason_summary": "User is on parental   │                   │
│  │     leave and will return in 3 months",          │                   │
│  │   "suggested_action": {                          │                   │
│  │     "type": "pause",                             │                   │
│  │     "duration_months": 3                         │                   │
│  │   }                                              │                   │
│  │ }                                                │                   │
│  └──────────────────────┬──────────────────────────┘                    │
│                         │                                               │
│  Step 5: STRIPE EXECUTION                                               │
│  ┌──────────────────────▼──────────────────────────┐                    │
│  │ Based on intent:                                 │                   │
│  │                                                  │                   │
│  │ OFFER_PAUSE →                                    │                   │
│  │   Show "Pause for N months?" in modal            │                   │
│  │   On accept → Stripe Pause Collection API        │                   │
│  │                                                  │                   │
│  │ OFFER_DISCOUNT →                                 │                   │
│  │   Show "X% off for N months?" in modal           │                   │
│  │   On accept → Stripe apply coupon to sub         │                   │
│  │                                                  │                   │
│  │ OFFER_DOWNSELL →                                 │                   │
│  │   Show "Switch to Lite tier?" in modal           │                   │
│  │   On accept → Stripe switch price (no proration) │                   │
│  │                                                  │                   │
│  │ OFFER_TRIAL_EXTENSION →                          │                   │
│  │   Show "Extend trial + setup guide?" in modal    │                   │
│  │   On accept → Stripe extend trial_end            │                   │
│  │                                                  │                   │
│  │ PROCESS_CANCEL →                                 │                   │
│  │   Show "We're sorry to see you go" message       │                   │
│  │   → Stripe cancel subscription at period end     │                   │
│  └──────────────────────┬──────────────────────────┘                    │
│                         │                                               │
│  Step 6: CONFIRMATION                                                   │
│  ┌──────────────────────▼──────────────────────────┐                    │
│  │ Modal displays confirmation message              │                   │
│  │ ChurnSession record updated with outcome         │                   │
│  │ Modal auto-closes after 3 seconds                │                   │
│  └─────────────────────────────────────────────────┘                    │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 4. Functional Requirements

### FR-1: Embeddable JS Snippet

| ID     | Requirement                                                                                          |
| ------ | ---------------------------------------------------------------------------------------------------  |
| FR-1.1 | Snippet is a single `<script>` tag with a `data-api-key` and `data-cancel-selector` attribute.       |
| FR-1.2 | Snippet attaches a click listener to the CSS selector and calls `preventDefault()`.                  |
| FR-1.3 | Snippet renders an iframe-based dark-mode modal overlay (z-index: 999999).                           |
| FR-1.4 | Snippet exposes `window.ChurnRescue.init({ stripeCustomerId, tier, lastActive, ... })` for the founder to pass backend variables. |
| FR-1.5 | Snippet bundle size must be < 15 KB gzipped.                                                         |
| FR-1.6 | Snippet must not conflict with the host page's CSS or JS (shadow DOM or iframe isolation).           |

### FR-2: Session Management

| ID     | Requirement                                                                                         |
| ------ | --------------------------------------------------------------------------------------------------- |
| FR-2.1 | `POST /api/session/start` creates a new `ChurnSession` with status `ACTIVE`.                        |
| FR-2.2 | Each session has a UUID, links to the tenant API key, and stores all telemetry context.             |
| FR-2.3 | Sessions expire after 15 minutes of inactivity (status → `EXPIRED`).                                |
| FR-2.4 | A session can have at most 5 message exchanges (hard cap to prevent abuse).                         |

### FR-3: AI Conversation

| ID     | Requirement                                                                                          |
| ------ | ---------------------------------------------------------------------------------------------------  |
| FR-3.1 | The opening message is dynamically generated based on telemetry (not a static template).             |
| FR-3.2 | If `last_active_date` > 14 days ago → Gemini asks about onboarding/setup difficulty.                 |
| FR-3.3 | If `last_active_date` ≤ 7 days ago → Gemini asks about competitor switching or feature gaps.         |
| FR-3.4 | User messages are capped at 2000 characters.                                                         |
| FR-3.5 | Gemini must classify intent within 1-3 exchanges. No open-ended conversations.                       |

### FR-4: Intent Classification & Offer-Routing Priority Hierarchy

| ID     | Requirement                                                                                         |
| ------ | --------------------------------------------------------------------------------------------------- |
| FR-4.1 | Gemini outputs a strict JSON schema with `intent`, `confidence`, `churn_reason_summary`, and `suggested_action`. |
| FR-4.2 | `intent` is one of: `OFFER_PAUSE`, `OFFER_DISCOUNT`, `OFFER_DOWNSELL`, `OFFER_TRIAL_EXTENSION`, `PROCESS_CANCEL`. |
| FR-4.3 | `confidence` is a float 0.0–1.0. If < 0.6, Gemini must ask a follow-up instead of classifying.      |
| FR-4.4 | Inactive users (> 14 days) must NEVER receive `OFFER_DISCOUNT` — route via the priority hierarchy below. |

#### Offer-Routing Priority Hierarchy (Phase 4A)

When multiple signals exist, classification MUST follow this strict priority order:

1. **Explicit underutilization** (wasted tokens, unused seats, unused Pro tier) → **`OFFER_DOWNSELL`** (Secret Lite Tier Downsell; overrides passive inactivity telemetry whenever `tenant.lite_price_id` is configured).
2. **Trialing status or setup/onboarding friction** → **`OFFER_TRIAL_EXTENSION`** (Free Time-Reset + Setup Trial Extension: `7–21` days + `tenant.onboarding_url`).
3. **Temporary break / off-season / 21+ days inactive** without quota or onboarding complaint → **`OFFER_PAUSE`**.
4. **Pure price objection** (active user) → **`OFFER_DISCOUNT`**.
5. **Explicit refusal / shutdown** → **`PROCESS_CANCEL`**.

### FR-5: Stripe Execution

| ID     | Requirement                                                                                         |
| ------ | --------------------------------------------------------------------------------------------------- |
| FR-5.1 | `OFFER_PAUSE` → Stripe `pause_collection` on the subscription (behavior: `void`, max 3 months).     |
| FR-5.2 | `OFFER_DISCOUNT` → Create/attach a repeating Stripe Coupon (`5–30%` off, `1–3` months).             |
| FR-5.3 | `OFFER_DOWNSELL` → Switch subscription price item to `tenant.lite_price_id` (`proration_behavior="none"`). |
| FR-5.4 | `OFFER_TRIAL_EXTENSION` → Extend `trial_end` (`7` to `tenant.max_trial_extension_days`, `proration_behavior="none"`) and surface `tenant.onboarding_url`. |
| FR-5.5 | `PROCESS_CANCEL` → Cancel subscription at `period_end` (not immediate).                             |
| FR-5.6 | User must explicitly accept the offer in the modal before any Stripe mutation is executed.          |
| FR-5.7 | If the user declines the offer (or a retention mutation fails after retry) → execute `cancel_at_period_end=True`. |
| FR-5.8 | All Stripe mutations are logged in the `ChurnSession` record with outcome and error details if any. |

---

## 4B & 4C Roadmap Scope (Deferred Post-4A)

| Phase     | Deliverable                                                      | Status   |
| --------- | ---------------------------------------------------------------- | -------- |
| Phase 4A  | **Offer 2 (Secret Lite Tier Downsell)** & **Offer 3 (Free Time-Reset + Setup Trial Extension)** | Active Next |
| Phase 4B  | **Offer 4 (SLA Credit + pgvector RAG)** & **Offer 5 (Feature Unlock Webhook)** | Deferred |
| Phase 4C  | **90-day commission webhook ledger** (`invoice.payment_succeeded`) | Deferred |

---

## 5. Non-Functional Requirements

| Category        | Requirement                                                           |
| --------------- | --------------------------------------------------------------------- |
| **Latency**     | Session start (incl. Gemini call) must respond in < 4 seconds.        |
| **Latency**     | Message exchange must respond in < 3 seconds.                         |
| **Availability**| If Gemini API is down, return a graceful static fallback message.     |
| **Availability**| If Stripe API is down, log the action and queue it for manual retry.  |
| **Security**    | All traffic over HTTPS. Tenant API keys hashed with bcrypt.           |
| **Privacy**     | No PII is stored in Gemini prompts beyond what the founder provides.  |
| **Scale**       | V1 target: support 100 concurrent churn sessions.                     |

---

## 6. Out-of-Scope (V1 Hard Lock)

> [!CAUTION]
> The following features are explicitly **NOT** in V1. Do not build, design for, or accept PRs that introduce them.

| Feature                               | Reason                                                     |
| ------------------------------------- | ---------------------------------------------------------- |
| ❌ Voice/Audio Pipelines              | Adds Whisper/Deepgram dependency; text-only for V1.        |
| ❌ Razorpay / Paddle / Lemon Squeezy  | Stripe-only for V1. Payment provider abstraction is V2.    |
| ❌ Founder Analytics Dashboard        | No dashboard UI. Founders query Neon directly or use exports. |
| ❌ Multi-language Support             | English only for V1.                                       |
| ❌ A/B Testing Framework              | No experimentation infra. Single prompt strategy.          |
| ❌ Email Follow-up Sequences          | No email integration (SendGrid, Resend, etc.).             |
| ❌ Mobile SDK (iOS/Android)           | Web embed only.                                            |
| ❌ Conversation Memory Across Sessions| Each cancellation attempt is a fresh session.              |
| ❌ Custom AI Model Fine-tuning        | Use Gemini base models with structured prompting.          |
| ❌ White-label Branding               | Modal uses our default dark-mode theme.                    |

---

## 7. Success Metrics (Post-Launch)

These are measured **after** V1 ships, not during build:

| Metric                        | Target         |
| ----------------------------- | -------------- |
| Churn interception rate       | > 60% of cancel clicks open the modal |
| Conversation completion rate  | > 70% of opened modals reach intent classification |
| Retention save rate           | > 25% of classified intents result in Pause or Discount acceptance |
| Data quality improvement      | < 10% of churn reasons classified as "unclear/other" |
| Median session duration       | < 90 seconds   |

---

## 8. Glossary

| Term               | Definition                                                                     |
| ------------------ | ------------------------------------------------------------------------------ |
| **Tenant**         | A SaaS founder who installs Churn-Rescue on their site.                        |
| **Subscriber**     | The tenant's end-user who is attempting to cancel.                             |
| **ChurnSession**   | A single cancellation interception event, from modal open to outcome.          |
| **Interception**   | The act of catching a cancel button click before it reaches the native handler.|
| **Intent**         | The AI-classified category of the user's cancellation reason.                  |
| **Telemetry**      | Contextual data about the subscriber passed from the founder's backend.        |
