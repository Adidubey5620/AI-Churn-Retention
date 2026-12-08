# Churn-Rescue Backend

FastAPI + PostgreSQL/pgvector (Neon) + Google Gemini + Stripe

## Quick Start (Development)

### 1. Prerequisites

- Python 3.11+
- [`uv`](https://docs.astral.sh/uv/) (native project & dependency manager)
- A Neon PostgreSQL database
- Google Gemini API key
- Stripe test-mode API keys

### 2. Initialize / Sync Dependencies (`uv`)

This backend is a native `uv` project managed via `pyproject.toml` and `uv.lock`.

```bash
cd backend/

# If pyproject.toml and uv.lock already exist:
uv sync

# If initializing from scratch (one-time setup):
uv init
uv add fastapi uvicorn "sqlalchemy[asyncio]" asyncpg pydantic pydantic-settings google-genai python-dotenv structlog slowapi httpx bcrypt alembic
# Phase 2:
uv add stripe
```

### 3. Configure Environment

```bash
cp .env.example .env
# Fill in DATABASE_URL, GEMINI_API_KEY, STRIPE_SECRET_KEY, etc.
```

### 4. Run Database Migrations

```bash
uv run alembic upgrade head
```

### 5. Seed Development Tenant

```bash
uv run python seed_dev.py
# Note the printed API key — use it as X-Api-Key in test requests
```

### 6. Start the Server

```bash
uv run uvicorn app.main:app --reload
```

API will be available at: http://localhost:8000
Interactive docs: http://localhost:8000/docs

---

## Phase 1 Verification (Manual Checks)

```bash
# 1. Health check
curl http://localhost:8000/api/health

# 2. Auth: reject invalid key
curl -X POST http://localhost:8000/api/session/start \
  -H "X-Api-Key: wrong-key" \
  -H "Content-Type: application/json" \
  -d '{"stripe_customer_id":"cus_test123","subscription_tier":"pro","last_active_date":"2026-10-01","monthly_spend_usd":49}'

# 3. Session start — inactive user (21+ days ago)
curl -X POST http://localhost:8000/api/session/start \
  -H "X-Api-Key: churn-rescue-dev-key-12345" \
  -H "Content-Type: application/json" \
  -d '{
    "stripe_customer_id": "cus_test123ABC",
    "subscription_tier": "pro",
    "last_active_date": "2026-11-01",
    "monthly_spend_usd": 49.00,
    "custom_context": {"seats": "5"}
  }'

# 4. Session start — active user (today)
curl -X POST http://localhost:8000/api/session/start \
  -H "X-Api-Key: churn-rescue-dev-key-12345" \
  -H "Content-Type: application/json" \
  -d '{
    "stripe_customer_id": "cus_test456DEF",
    "subscription_tier": "pro",
    "last_active_date": "2026-11-30",
    "monthly_spend_usd": 49.00
  }'

# 5. Send a message (replace SESSION_ID with the id from start response)
curl -X POST http://localhost:8000/api/session/SESSION_ID/message \
  -H "X-Api-Key: churn-rescue-dev-key-12345" \
  -H "Content-Type: application/json" \
  -d '{"user_message": "Honestly it is just too expensive for us right now."}'
```

---

## Project Structure

See `AGENTS.md` in the repo root for full project structure and engineering rules.
