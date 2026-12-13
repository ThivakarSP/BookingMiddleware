# Adaptive Booking Platform — Middleware & Dual-Portal Suite

A concurrency-safe, domain-agnostic **ticket & resource booking middleware** built with FastAPI, SQLite (WAL), Redis, and RabbitMQ, paired with two standalone Vite/React/Tailwind SPAs: a **Customer Booking SaaS** and an **Admin Operations Console**.

---

## Core Capabilities

- **5 Pluggable Booking Strategies**: `seat_based`, `capacity_based`, `slot_based`, `resource_based`, and `inventory_based`, configured declaratively via `config/domains/*.yaml`.
- **Concurrency & Rate Control**: Per-user, per-IP, per-domain, and global Redis sliding-window rate limits (`config/rate_limit_defaults.yaml`), per-domain SQLite transaction serialization, and an optional AIMD adaptive concurrency controller (`RATE_LIMIT_STRATEGY=adaptive`).
- **Overflow Queuing**: Rate-limited requests are buffered in RabbitMQ (`202 Accepted` + `message_id`) and drained asynchronously by `booking_worker` rather than dropped.
- **Two-Stage Fraud Detection**: Synchronous rule-based pre-filter (`config/fraud_rules.yaml`) + async Gemini 2.5 Flash LLM deep scoring (`src/fraud_scoring/llm_scorer.py`) that cancels high-risk holds (`risk_score >= 0.8`).
- **Statistical Anomaly Detection**: Rolling-window `μ + 3σ` detector (`config/anomaly_rules.yaml`) across volume, user concentration, resource concentration, and user velocity.
- **RBAC v1 API, Auth Hardening & Real-Time SSE**: Short-lived JWT access tokens (`1800s`) with single-use rotating refresh tokens, production `JWT_SECRET` startup guard, rate-limited auth endpoints, `require_admin` RBAC across both `/api/v1/admin/*` and legacy `/admin/*`, and single-use SSE ticket streaming (`POST /api/v1/admin/stream-ticket`).
- **Production Database & Worker Decoupling**: Configurable `DATABASE_URL` supporting SQLite (WAL, local default) and PostgreSQL (`psycopg` + `pg_advisory_xact_lock` + `with_for_update()`), Alembic migrations, and standalone worker process mode (`EMBEDDED_WORKERS=false` + `python -m src.workers.main`).

---

## Architecture & Booking Strategies

```
Customer SPA (/) ──┐
Admin SPA (/admin/)┼──HTTP/SSE──► FastAPI Gateway (src/gateway/api.py, routers_v1.py)
Legacy Clients ────┘                   │
                              ┌────────┴────────┐
                              │                 │
                        Rate Limiter      Fraud Pre-Filter
                        (Redis, 4 scopes) (block / flag / pass)
                              │                 │
                              └────────┬────────┘
                                       │
                         Booking Engine + Strategy Layer
                   (reserve / pay / commit / cancel / reschedule)
                                       │
          ┌────────────────────────────┼────────────────────────────┐
          │                            │                            │
     SQLite (WAL)                  RabbitMQ                   Async Workers
   (bookings, users,          (per-domain overflow         ┌────────────────────────┐
    payments, audit)           & fraud_scoring)            │ booking_worker         │
                                                           │ fraud_worker           │
                                                           │ anomaly_detector       │
                                                           │ controller_loop (AIMD) │
                                                           │ hold_expiration_sweeper│
                                                           └────────────────────────┘
```

### 5 Booking Strategies (`src/engine/strategies.py`)

| Strategy (`booking_type`) | Class | Behavior | Domain Config (`config/domains/*.yaml`) |
|---|---|---|---|
| `seat_based` | `SeatBasedStrategy` | Individual row/seat map (`A-1`), section-tiered pricing, strict single-seat locking | `seat_booking.yaml` |
| `capacity_based` | `CapacityBasedStrategy` | Pool/zone headcount tracking with configurable overbooking tolerance | `capacity_booking.yaml` |
| `slot_based` | `SlotBasedStrategy` | Fixed-duration calendar time-slots (`YYYY-MM-DDTHH:MM`), provider catalog, rescheduling | `slot_booking.yaml` |
| `resource_based` | `ResourceBasedStrategy` | Date-range resource/room reservations (`start_date`/`end_date`) with overlap conflict detection & nightly pricing | `hotel_booking.yaml` |
| `inventory_based` | `InventoryBasedStrategy` | SKU/ticket-tier stock counters (`EARLYBIRD`, `GENERAL`, `VIP`) with atomic quantity holds | `standing_event.yaml` |

### Supported Domain Configs (`config/domains/*.yaml`)

| Domain | `unit_type` | `booking_type` | Hold TTL | Cancellation Rule | Capacity Mode | Resource ID Format |
|---|---|---|---|---|---|---|
| `seat_booking` | `seat` | `seat_based` | 120 s | `strict_no_refunds` | `strict` (cap `1`) | `^[A-Z]-[0-9]+$` (e.g. `A-1`) |
| `capacity_booking` | `general_admission` | `capacity_based` | 120 s | `allowed` | `overbooking_allowed` (`5.0%`, cap `50`) | `^[A-Z0-9_]+$` (e.g. `VIP_AREA_1`) |
| `slot_booking` | `time_slot` | `slot_based` | 120 s | `allowed_24h_prior` | `strict` (cap `1`) | `YYYY-MM-DDTHH:MM` |
| `hotel_booking` | `room` | `resource_based` | 300 s | `allowed` | `strict` (cap `1`) | `^ROOM-[A-Z0-9-]+$` (e.g. `ROOM-101`) |
| `standing_event` | `ticket_tier` | `inventory_based` | 120 s | `strict_no_refunds` | `strict` (cap `1000`) | `^(VIP\|GENERAL\|EARLYBIRD)$` |

### Component Map

| Path | Role |
|---|---|
| `src/gateway/api.py` | FastAPI app, lifespan workers (`EMBEDDED_WORKERS`), legacy routes/redirects, built SPA mounts |
| `src/gateway/routers_v1.py` | `/api/v1` public, `/api/v1/admin/auth`, `/api/v1/admin/*` RBAC, HMAC webhooks & SSE routes |
| `src/gateway/auth.py` | PBKDF2 hashing, HS256 access/refresh JWTs, SSE tickets, `require_admin`, `JWT_SECRET` prod guard |
| `src/gateway/middleware.py` | Redis-backed 4-scope booking rate limiter + auth endpoint rate limiter (`enforce_auth_rate_limit`) |
| `src/data/database.py` | `DATABASE_URL` engine factory (SQLite WAL vs PostgreSQL `pool_pre_ping`) |
| `src/workers/main.py` | Standalone worker entrypoint (`python -m src.workers.main`) with Redis `worker:heartbeat` |
| `src/engine/booking_engine.py` | Strategy-delegating engine (`reserve`, `commit`, `cancel`, `reschedule`, `get_availability`) |
| `src/engine/strategies.py` | 5 `BookingStrategy` implementations (`Seat`, `Capacity`, `Inventory`, `Slot`, `Resource`) |
| `src/engine/domain_adapter.py` | Pydantic `DomainConfig` schema with `unit_type` -> `booking_type` inference |
| `src/engine/state_store.py` | SQLAlchemy queries, overlap checks, hold expiration sweeper |
| `src/data/models.py` | ORM models: `Booking`, `User`, `Payment`, `AuditLog`, `RateLimitState`, `FraudScore`, `AnomalyAlert` |
| `src/fraud_scoring/` | Stage 1 pre-filter (`pre_filter.py`) + Stage 2 Gemini scorer (`llm_scorer.py`) |
| `src/anomaly/detector.py` | Rolling-window `μ + 3σ` anomaly detector |
| `src/concurrency_controller/` | AIMD adaptive rate-limit controller (`controller.py`, `policy.py`) |
| `apps/customer/` | Customer Booking SaaS (Vite + React 19 + Tailwind CSS) |
| `apps/admin/` | Admin Operations Console (Vite + React 19 + Tailwind CSS) |

---

## Local Setup & Running

### Prerequisites

- Python 3.10+
- Node.js 18+ & npm (for building the Customer & Admin SPAs)
- Docker & Docker Compose (for Redis & RabbitMQ)

### 1. Python Environment

```bash
git clone https://github.com/ThivakarSP/BookingMiddleware.git
cd BookingMiddleware

python -m venv venv
# Windows:
venv\Scripts\activate
# macOS/Linux:
source venv/bin/activate

pip install -e ".[dev]"
```

### 2. Environment Configuration

```bash
cp .env.example .env
```

Key variables in `.env`:
- `DATABASE_URL` — `sqlite:///booking.db` (local default) or `postgresql+psycopg://...` (install with `pip install -e ".[postgres,dev]"`)
- `APP_ENV` / `JWT_SECRET` — set `APP_ENV=production` and a strong non-default `JWT_SECRET` in production (startup fails fast otherwise)
- `EMBEDDED_WORKERS` / `WORKER_COUNT` — `true` (default, runs workers inside FastAPI lifespan) or `false` to run standalone `python -m src.workers.main`
- `PAYMENT_WEBHOOK_SECRET` — HMAC-SHA256 secret for `POST /api/v1/payments/webhook` signature verification
- `GEMINI_API_KEY` — optional Gemini API key for Stage 2 LLM fraud scoring (falls back to mock `0.0` score if unset)
- `RATE_LIMIT_STRATEGY` — `static` (default) or `adaptive` (enables the AIMD loop)
- `RABBITMQ_URL` — `amqp://guest:guest@localhost:5672/`
- `REDIS_URL` — `redis://localhost:6379/0`

### 3. Database Migrations & Production Deployment

Run Alembic migrations before starting against a new or upgraded database:

```bash
alembic upgrade head
```

For multi-replica / production deployments:
- **PostgreSQL**: install `pip install -e ".[postgres]"` and point `DATABASE_URL` at PostgreSQL; `src/engine/state_store.py` uses `pg_advisory_xact_lock` + `SELECT ... FOR UPDATE` for cross-replica concurrency safety.
- **Standalone Workers**: set `EMBEDDED_WORKERS=false` on the API server and run workers separately via `python -m src.workers.main` (publishes Redis `worker:heartbeat` telemetry monitored by `/api/v1/admin/system/health`).
- **Docker Compose & Multi-Stage `Dockerfile`**: `Dockerfile` builds both `apps/customer` and `apps/admin` (`dist/`) in Node 20 and bundles them into Python 3.11. `docker-compose.yml` orchestrates `postgres`, `redis`, `rabbitmq`, `migrate` (`alembic upgrade head`), `api` (`EMBEDDED_WORKERS=false`), and `worker` (`python -m src.workers.main`).

### 4. Start Local Infrastructure (Docker Compose)

```bash
# Local dev (SQLite + Redis + RabbitMQ):
docker-compose up -d redis rabbitmq

# Or full production-style stack (Postgres + migrate + API + standalone worker):
docker-compose up --build
```

### 5. Build the Customer & Admin Frontends

FastAPI automatically serves the compiled `dist/` bundles when present:

```bash
# Customer SaaS (served at /)
cd apps/customer && npm install && npm run build && cd ../..

# Admin Console (served at /admin/)
cd apps/admin && npm install && npm run build && cd ../..
```

*(For frontend HMR during development, run `npm run dev` in `apps/customer` on `:5173` or `apps/admin` on `:5174`.)*

### 6. Start the FastAPI Server

```bash
uvicorn src.gateway.api:app --host 127.0.0.1 --port 8000
```

| URL | Service |
|---|---|
| `http://127.0.0.1:8000/` | Customer Booking SaaS |
| `http://127.0.0.1:8000/admin/` | Admin Operations Console |
| `http://127.0.0.1:8000/docs` | OpenAPI / Swagger UI |

---

## Customer SaaS & Admin Operations Console

### Demo Credentials (Auto-Seeded on Startup)

| Portal | Email | Password | Role |
|---|---|---|---|
| Customer SaaS | `customer@adaptivebooking.io` | `Customer@1234` | `customer` |
| Admin Console | `admin@adaptivebooking.io` | `Admin@1234` | `admin` |

### Customer SaaS (`apps/customer`)

| Route | View |
|---|---|
| `/` | Landing page & platform overview |
| `/explore` | Filterable catalog of all YAML-configured booking domains |
| `/book/:domain` | Strategy-aware booking workspace with live SSE availability & countdown holds |
| `/my-bookings` | Active holds, payment drawer, confirm/cancel/reschedule actions |
| `/profile` | Customer account profile |
| `/login`, `/register` | Customer JWT authentication |

### Admin Operations Console (`apps/admin`)

Separate SPA mounted at `/admin/` with its own login (`/admin/login` via `/api/v1/admin/auth/login`) and 15 operational modules:

| Route | Module |
|---|---|
| `/admin/overview` | Operations Overview (throughput, queues, security posture) |
| `/admin/bookings-ops` | Booking Operations (search, `force-cancel`, `force-confirm`) |
| `/admin/domains` | Domain Management (create/update YAML-backed domains) |
| `/admin/configs` | Booking Configuration (hold TTLs, cancellation rules, pricing) |
| `/admin/capacity` | Capacity & Inventory (zone capacities, overbooking %, SKU tiers) |
| `/admin/seats` | Seat Layout & Locks (row/column editor & live lock viewer) |
| `/admin/slots` | Slots & Resources (time-slot schedules & hotel/resource catalogs) |
| `/admin/queues` | Queue Monitoring (RabbitMQ overflow queues & job states) |
| `/admin/rate-limiter` | AIMD Rate Limiter (per-scope limits & Redis counter telemetry) |
| `/admin/analytics` | Traffic Analytics (time-series & strategy distribution) |
| `/admin/fraud` | Fraud & Anomaly Detection (blacklist, LLM scores, `μ+3σ` alert ack) |
| `/admin/health` | System Health (FastAPI, SQLite WAL, Redis, RabbitMQ diagnostics) |
| `/admin/users` | User Management (customer/admin roles & active status) |
| `/admin/audit-logs` | Audit Logs (chronological administrative & security trail) |
| `/admin/settings` | Platform Settings (global rate limit, fraud, and anomaly thresholds) |

---

## API Namespaces & SSE Streams

### Auth, RBAC & Security Controls

- **Short-lived Access & Rotating Refresh Tokens**: `/api/v1/auth/register`, `/api/v1/auth/login`, and `/api/v1/admin/auth/login` issue 30-minute access tokens (`ACCESS_TOKEN_EXPIRY_SECS=1800`) and 7-day single-use refresh tokens (`REFRESH_TOKEN_EXPIRY_SECS=604800`). Clients rotate tokens via `POST /api/v1/auth/refresh` and `POST /api/v1/admin/auth/refresh`; reusing a revoked refresh token returns `401`.
- **Auth Rate Limiting**: `/api/v1/auth/{register,login,refresh}` and `/api/v1/admin/auth/{login,refresh}` are protected by `enforce_auth_rate_limit` (`20` attempts / `60s` per IP, returning `429`).
- **Production `JWT_SECRET` Guard**: When `APP_ENV` or `ENV` is `production`/`prod`, startup and token operations fail fast if `JWT_SECRET` is unset or matches the dev default.
- **Strict RBAC**: Both `/api/v1/admin/*` and legacy `/admin/*` endpoints require a valid `admin` role JWT (`require_admin`).

### Public v1 API (`/api/v1`)

| Group | Endpoints |
|---|---|
| Auth & Profile | `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `POST /api/v1/auth/refresh`, `GET /api/v1/auth/me`, `GET/PATCH /api/v1/users/profile`, `GET /api/v1/users/bookings` |
| Discovery | `GET /api/v1/domains`, `GET /api/v1/domains/{domain_name}`, `GET /api/v1/availability/{domain_name}` |
| Bookings | `POST /api/v1/bookings`, `GET /api/v1/bookings/{booking_id}`, `POST /api/v1/bookings/{booking_id}/pay`, `POST /api/v1/bookings/{booking_id}/commit`, `POST /api/v1/bookings/{booking_id}/cancel`, `POST /api/v1/bookings/{booking_id}/reschedule` |
| Payments & Webhooks | `POST /api/v1/bookings/{booking_id}/payment-intent`, `POST /api/v1/payments/webhook` |
| Queue | `GET /api/v1/queue/{message_id}` |

#### Payment Intent & HMAC Webhook Verification

1. `POST /api/v1/bookings/{booking_id}/payment-intent` creates/reuses a pending `Payment` record (`provider_ref`, `amount`, `currency`) and returns a canonical HMAC-SHA256 `hmac_signature`.
2. `POST /api/v1/payments/webhook` validates the `X-Webhook-Signature` header (`hmac.compare_digest` using `PAYMENT_WEBHOOK_SECRET` against the raw body or canonical `booking_id:provider_ref:amount:currency`), rejects missing/invalid signatures with `401`, marks the payment `verified`, commits the booking atomically, and writes an `AuditLog` (`payment.webhook_verified`).

### RBAC-Protected Admin v1 API (`/api/v1/admin`)

Requires a valid `admin` JWT (issued by `POST /api/v1/admin/auth/login` / rotated via `POST /api/v1/admin/auth/refresh`; `GET /api/v1/admin/auth/me`):

- **Operations & Bookings**: `GET /api/v1/admin/dashboard/overview`, `GET /api/v1/admin/bookings`, `POST /api/v1/admin/bookings/{id}/force-cancel`, `POST /api/v1/admin/bookings/{id}/force-confirm`
- **Domain & Strategy Config**: `GET/POST /api/v1/admin/domains`, `PUT /api/v1/admin/domains/{domain}`, `GET /api/v1/admin/configurations`, `PUT /api/v1/admin/configurations/{domain}`, `GET/PUT /api/v1/admin/seats/{domain}`, `GET/PUT /api/v1/admin/capacity/{domain}`, `GET/PUT /api/v1/admin/slots/{domain}`, `GET/PUT /api/v1/admin/resources/{domain}`, `GET/PUT /api/v1/admin/inventory/{domain}`
- **Telemetry, Security & Governance**: `GET /api/v1/admin/queue`, `GET /api/v1/admin/rate-limits`, `PUT/POST /api/v1/admin/rate-limits/config`, `GET /api/v1/admin/analytics`, `GET /api/v1/admin/fraud`, `POST /api/v1/admin/fraud/blacklist`, `POST /api/v1/admin/fraud/alerts/{alert_id}/ack`, `GET /api/v1/admin/system/health`, `GET /api/v1/admin/users`, `PATCH /api/v1/admin/users/{user_id}`, `GET /api/v1/admin/audit-logs`, `GET/PUT /api/v1/admin/settings`

### Real-Time SSE Streams

- `GET /api/v1/stream/availability/{domain_name}` — Streams JSON availability snapshots whenever state changes (2 s poll interval with `: ping` heartbeats).
- `POST /api/v1/admin/stream-ticket` -> `GET /api/v1/admin/stream?ticket=...` — Issues a 60 s single-use SSE ticket (never exposing JWTs in URLs) and streams live admin overview telemetry every 3 s.

### Legacy Compatibility Routes

Maintained alongside `/api/v1` (with `/admin/*` gated by `require_admin`):
- `POST /bookings`, `GET /bookings/{booking_id}`, `POST /bookings/{booking_id}/commit`, `POST /bookings/{booking_id}/cancel`, `GET /queue/{message_id}`
- `GET /admin/stats`, `GET /admin/bookings`, `GET /admin/rate-limits`, `GET /admin/fraud-scores`, `GET /admin/anomaly-alerts`, `GET /admin/queue-status`

---

## Testing & CI

### Backend Tests

```bash
pytest tests/
```

End-to-end verification scripts (isolated temporary SQLite / TestClient):

```bash
python verify_api.py
python verify_queue.py
python verify_anomaly.py
```

Test modules in `tests/`:
- `tests/test_strategies.py` — Unit tests for all 5 booking strategies and hold/cancellation/overlap rules
- `tests/test_api_v1_and_concurrency.py` — v1 auth/RBAC, refresh rotation, SSE tickets, HMAC webhooks, Postgres/Alembic checks, concurrency locking, and admin ops
- `tests/test_engine.py` — Core `BookingEngine` reservation and capacity tests
- `tests/test_fraud_scoring.py` — Stage 1 pre-filter (including timezone-aware odd-hour checks) and Stage 2 LLM fraud scoring tests
- `tests/test_anomaly_detector.py` — Rolling-window `μ + 3σ` anomaly detection tests
- `tests/test_concurrency_controller.py` — AIMD concurrency controller and worker utilization tests

### Frontend Tests & Lint

```bash
cd apps/customer && npm test && npx oxlint src && cd ../..
cd apps/admin && npm test && npx oxlint src && cd ../..
```

Both suites use Node's built-in test runner (`node --test tests`) to verify token persistence, single-flight refresh rotation, SSE ticket streaming, and error handling.

### CI Pipeline

`.github/workflows/ci.yml` runs on pushes and pull requests to `main`:
- **Backend**: `python -m compileall -q src`, `alembic upgrade head` on SQLite, and `pytest tests/`
- **Frontend**: `npm test` and `npm run build` for both `apps/customer` and `apps/admin`

## Prometheus and Grafana

Start the containerized platform and monitoring services from the repository root:

```powershell
docker compose up -d --build api worker prometheus grafana
```

[Prometheus](http://localhost:9090) scrapes the API at `api:8000/metrics` and the standalone worker at `worker:9101/metrics` every 15 seconds. [Grafana](http://localhost:3000) provisions the Booking Prometheus datasource and **Adaptive Booking Middleware Overview** dashboard at startup. Initial local Grafana credentials are `admin` / `admin`. Set `GRAFANA_ADMIN_USER` and `GRAFANA_ADMIN_PASSWORD` before first startup for a deployment. Both monitoring UIs bind to loopback on the host.

For the Docker Desktop host API on port 8001 with embedded workers, set `$env:PROMETHEUS_CONFIG='./monitoring/prometheus/host.yml'` in PowerShell and run `docker compose up -d prometheus grafana`.

Each process exports its own counters. Embedded workers share the API registry. The scrape handler reads memory only. Queue depth samples come from RabbitMQ queue declarations during worker polls. Active holds are unexpired pending booking rows sampled by the sweeper. These gauges retain the last observation during dependency outages. Latency measures time to response headers, including streaming endpoints. The five-minute conversion panel compares confirmation and new-hold flow rates across the same window. User IDs, IP addresses, and concrete booking URLs are excluded from metric labels.
