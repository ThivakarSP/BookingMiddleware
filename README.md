# Adaptive Booking Platform — Middleware

A domain-agnostic **ticket booking middleware** built with FastAPI. It sits between vendor frontends and backend resources, handling high-concurrency booking traffic through an in-memory queue, adaptive rate limiting, LLM-based fraud scoring, and statistical anomaly detection.

---

## What This Is

This is **not** a booking application. It is a **middleware layer** that any ticket service (seats, slots, capacity, standing events) can plug into via a single REST API. The middleware handles:

- Concurrency control via per-user / per-IP / per-domain / global rate limits
- Overflow queuing — rate-limited requests are buffered and retried, not dropped
- Fraud detection in two stages: fast rule-based pre-filter + async LLM deep scoring (Gemini)
- Statistical anomaly detection on booking patterns (volume spikes, user/resource concentration)
- Adaptive rate limiting — an AIMD controller adjusts limits based on live latency and error signals

---

## Architecture

```
Vendor UIs  ──HTTP──►  FastAPI Gateway
                            │
                   ┌────────┴────────┐
                   │                 │
             Rate Limiter      Fraud Pre-Filter
             (4 scopes)        (block / flag / pass)
                   │                 │
                   └────────┬────────┘
                            │
                     Booking Engine
                  (reserve / commit / cancel)
                            │
              ┌─────────────┼──────────────┐
              │             │              │
           SQLite      In-Memory       Async Workers
            (WAL)        Queue         ┌──────────────┐
                      (overflow)       │ booking_worker│
                                       │ fraud_worker  │
                                       │ anomaly_detector│
                                       │ controller_loop │
                                       └──────────────┘
```

### Component Map

| Path | Role |
|---|---|
| `src/gateway/api.py` | FastAPI routes, lifespan task startup |
| `src/gateway/middleware.py` | Rate limiter — atomic upsert with window rollover |
| `src/engine/booking_engine.py` | Reserve / commit / cancel with capacity enforcement |
| `src/engine/domain_adapter.py` | Pydantic config model for domain YAML files |
| `src/data/models.py` | SQLAlchemy models: Booking, RateLimitState, FraudScore, AnomalyAlert |
| `src/data/queue_client.py` | Thread-safe in-memory FIFO queue with ack/nack/retry |
| `src/workers/booking_worker.py` | Drains per-domain overflow queues |
| `src/workers/fraud_worker.py` | Drains `fraud_scoring` queue, calls LLM, cancels high-risk bookings |
| `src/fraud_scoring/pre_filter.py` | Rule-based filter: blacklist, impossible travel, suspicious flag |
| `src/fraud_scoring/llm_scorer.py` | Gemini 2.5 Flash async scorer — returns `risk_score` + `risk_factors` |
| `src/anomaly/detector.py` | Rolling-window μ+3σ spike detector per domain |
| `src/concurrency_controller/controller.py` | AIMD control loop — adjusts rate limits every 5 s |
| `src/concurrency_controller/policy.py` | AIMD policy: ×0.5 on stress, +10 on healthy |
| `config/domains/*.yaml` | Per-domain rules (capacity, hold duration, cancellation policy) |

---

## Booking Lifecycle

```
POST /bookings
    │
    ├─ pre_filter → block  →  403 (logged to fraud_scores)
    │
    ├─ rate_limit → 429    →  enqueue(domain)  →  202 + message_id
    │                              └─ booking_worker drains async
    │
    └─ engine.reserve()    →  200 pending booking
            │
            ├─ pre_filter == flag  →  enqueue(fraud_scoring)
            │                              └─ fraud_worker → LLM score
            │                                     └─ score ≥ 0.8 → cancel
            │
            └─ pre_filter == pass  →  FraudScore(pass) saved

POST /bookings/{id}/commit  →  pending → confirmed
POST /bookings/{id}/cancel  →  any     → cancelled
```

---

## Fraud Scoring (Two-Stage)

**Stage 1 — Pre-filter** (synchronous, every request):
- Blocks known bad users (`blacklisted_users` in `fraud_rules.yaml`)
- Blocks impossible travel (travel_time_mins / distance_km below threshold)
- Flags `is_suspicious: true` in `extra_data` for async deep scoring

**Stage 2 — LLM Scorer** (async, flagged bookings only):
- Sends domain + user_id + extra_data to Gemini 2.5 Flash
- Receives `risk_score` (0.0–1.0) and `risk_factors` list
- If `risk_score ≥ 0.8` (configurable), the booking is cancelled automatically
- Falls back to mock score `0.0` if `GEMINI_API_KEY` is not set

---

## Anomaly Detection

Background task runs every `bucket_interval_seconds` (default 5 s). For each domain it extracts:
- `volume` — booking count in the bucket
- `user_concentration` — fraction of bookings from a single user
- `resource_concentration` — fraction targeting a single resource
- `max_user_velocity` — max bookings by one user in the bucket

Any feature exceeding `μ + 3σ` of its rolling window (after a warmup period) triggers an `AnomalyAlert` stored in the DB and visible in the admin dashboard.

---

## Adaptive Rate Limiting

Set `RATE_LIMIT_STRATEGY=adaptive` to enable. The controller loop runs every 5 s:

| Condition | Action |
|---|---|
| p99 latency > 500 ms **or** error rate > 5% | Multiply limit × 0.5 |
| p99 latency < 100 ms **and** error rate = 0% **and** queue depth ≤ 50 | Add +10 |
| Otherwise | Hold current limit |

Limits are bounded: global `[10, 5000]`, per_domain `[5, 1000]`.

---

## Setup

### Prerequisites
- Python 3.10+

### Install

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

### Configure

```bash
cp .env.example .env
# Set GEMINI_API_KEY if you want real LLM scoring
# Set RATE_LIMIT_STRATEGY=adaptive to enable AIMD controller
```

### Run

```bash
uvicorn src.gateway.api:app --reload --host 0.0.0.0 --port 8000
```

| URL | Description |
|---|---|
| `http://localhost:8000/` | Admin Dashboard |
| `http://localhost:8000/docs` | Swagger UI |
| `http://localhost:8000/apps/seat-booking-vendor/` | Seat booking vendor UI |
| `http://localhost:8000/apps/capacity-booking-vendor/` | Capacity booking vendor UI |

### Docker

```bash
docker-compose up --build
```

---

## API Reference

### `POST /bookings`

```json
{
  "domain": "seat_booking",
  "resource_id": "A-1",
  "extra_data": {}
}
```

Header: `X-User-Id: <user-id>` (optional, defaults to `anonymous`)

| Status | Meaning |
|---|---|
| `200` | Booking held — returns `booking_id`, `status: pending`, `hold_expires_at` |
| `202` | Rate-limited — queued, returns `message_id` to poll |
| `400` | Unknown domain or capacity full |
| `403` | Blocked by fraud pre-filter |

### `POST /bookings/{id}/commit`
Confirms a pending booking before hold expires. Returns `status: confirmed`.

### `POST /bookings/{id}/cancel`
Cancels a booking. Domains with `cancellation_rule: strict_no_refunds` reject confirmed cancellations.

### `GET /queue/{message_id}`
Poll status of a queued request. Returns `{ status, booking_id }`.

### Admin Endpoints

| Endpoint | Returns |
|---|---|
| `GET /admin/stats` | Booking counts per domain (pending/confirmed/cancelled/expired) |
| `GET /admin/bookings` | Last 200 bookings |
| `GET /admin/rate-limits` | Current rate limit state per scope |
| `GET /admin/fraud-scores` | Last 100 fraud score records with LLM reasoning |
| `GET /admin/anomaly-alerts` | Last 100 anomaly alerts |
| `GET /admin/queue-status` | Queue depth per domain |

---

## Configuration

### Domain Config (`config/domains/*.yaml`)

```yaml
domain_name: seat_booking
unit_type: seat
hold_duration_secs: 900          # 15-minute hold
cancellation_rule: strict_no_refunds
capacity_mode: strict            # or overbooking_allowed
overbooking_tolerance_percent: 0.0
resource_id_regex: "^[A-Z]-[0-9]+$"
max_capacity: 1
```

Add a new domain by dropping a new YAML file here — no code changes needed.

### Fraud Rules (`config/fraud_rules.yaml`)

```yaml
pre_filter:
  blacklisted_users: ["scammer_99", "bot_user"]
  impossible_travel_threshold: 0.1  # mins/km

llm_scorer:
  cancel_threshold: 0.8
```

### Rate Limits (`config/rate_limit_defaults.yaml`)

```yaml
window_secs: 60
limits:
  global: 1000
  per_domain: 200
  per_ip: 50
  per_user: 5
```

### Anomaly Rules (`config/anomaly_rules.yaml`)

```yaml
detector:
  bucket_interval_seconds: 5
  window_size: 30
  warmup_buckets: 5
thresholds:
  min_volume: 10
  min_user_concentration: 0.5
  min_resource_concentration: 0.5
  min_user_velocity: 5
```

---

## Testing

```bash
pytest -v
```

Smoke-test scripts for manual verification:

```bash
python verify_api.py       # Core booking lifecycle
python verify_queue.py     # Overflow queue and polling
python verify_fraud.py     # Pre-filter block/flag/pass
python verify_anomaly.py   # Anomaly detection
```

---

## Supported Domains

| Domain | Resource ID Format | Hold | Cancellation |
|---|---|---|---|
| `seat_booking` | `A-1` | 15 min | No refunds |
| `slot_booking` | configurable | configurable | configurable |
| `capacity_booking` | configurable | configurable | configurable |
| `standing_event` | configurable | configurable | configurable |
