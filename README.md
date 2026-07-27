# 🗂️ Booking Middleware Platform

A generic, domain-agnostic booking engine that serves as middleware between vendor front-end applications and backend resources. Supports multiple booking domains (seats, slots, capacity, standing events), adaptive rate limiting, fraud scoring, anomaly detection, and a queue-based overflow system — all through a single unified REST API.

---

## 📋 Table of Contents

- [Overview](#overview)
- [Architecture](#architecture)
- [Features](#features)
- [Project Structure](#project-structure)
- [Supported Domains](#supported-domains)
- [Prerequisites](#prerequisites)
- [Setup & Installation](#setup--installation)
- [Running the Server](#running-the-server)
- [API Reference](#api-reference)
- [Configuration](#configuration)
- [Frontend Apps](#frontend-apps)
- [Testing](#testing)

---

## Overview

The Booking Middleware Platform is a Python/FastAPI service that provides a unified booking API capable of handling different types of resources across multiple domains. It handles the full booking lifecycle — reserve, commit, and cancel — while enforcing configurable rate limits, running fraud detection, detecting anomalies, and buffering overflow traffic via an in-memory queue.

---

## Architecture

```
┌────────────────────────────────────────────────────────────┐
│                     Vendor Frontend Apps                    │
│         (seat-booking-vendor / capacity-booking-vendor)     │
└─────────────────────────────┬──────────────────────────────┘
                              │ HTTP
┌─────────────────────────────▼──────────────────────────────┐
│                        FastAPI Gateway                      │
│  ┌──────────────┐  ┌─────────────────┐  ┌───────────────┐  │
│  │ Rate Limiter │  │ Fraud Pre-Filter│  │Metrics Middle.│  │
│  └──────┬───────┘  └────────┬────────┘  └───────────────┘  │
│         │                   │                               │
│  ┌──────▼───────────────────▼────────────────────────────┐ │
│  │                   Booking Engine                       │ │
│  │  (seat_booking / slot_booking / capacity / standing)   │ │
│  └──────────────────────────┬───────────────────────────--┘ │
└─────────────────────────────┼──────────────────────────────┘
                              │
     ┌────────────────────────┼────────────────────────┐
     │                        │                         │
┌────▼──────┐     ┌───────────▼──────┐     ┌───────────▼────┐
│  SQLite   │     │  In-Memory Queue  │     │ Anomaly/Fraud  │
│    DB     │     │  (overflow buf.)  │     │ Worker Tasks   │
└───────────┘     └──────────────────┘     └────────────────┘
```

**Key components:**

| Component | Description |
|---|---|
| **Gateway** (`src/gateway/`) | FastAPI routes, request schemas, rate-limit middleware |
| **Booking Engine** (`src/engine/`) | Domain-specific reserve / commit / cancel logic |
| **Concurrency Controller** (`src/concurrency_controller/`) | Adaptive rate-limit signal collector and control loop |
| **Queue Client** (`src/data/queue_client.py`) | In-memory FIFO queue for overflow buffering |
| **Workers** (`src/workers/`) | Async workers that drain the overflow queue |
| **Fraud Scoring** (`src/fraud_scoring/`) | Rule-based pre-filter + optional LLM scoring |
| **Anomaly Detector** (`src/anomaly/`) | Background task that monitors booking patterns |
| **Frontend Apps** (`apps/`) | Static vendor UIs served by FastAPI |

---

## Features

- ✅ **Multi-domain booking** — seat, slot, capacity, standing event domains out of the box
- ✅ **Hold / commit / cancel lifecycle** — bookings are held for a configurable window before confirmation
- ✅ **Adaptive rate limiting** — per-user, per-IP, per-domain, and global limits with automatic overflow queuing
- ✅ **Fraud pre-filter** — configurable rule-based fraud scoring with block/flag/pass actions
- ✅ **LLM fraud scoring** — optional asynchronous deep scoring for flagged bookings
- ✅ **Anomaly detection** — background loop monitoring for unusual patterns
- ✅ **Queue overflow** — rate-limited requests are automatically queued and retried
- ✅ **Admin dashboard** — real-time stats, rate limits, fraud scores, anomaly alerts
- ✅ **YAML-driven config** — add new domains or change rules without touching code

---

## Project Structure

```
booking-middleware-platform/
├── apps/                          # Static frontend vendor applications
│   ├── admin-dashboard/           # Admin monitoring dashboard
│   ├── seat-booking-vendor/       # Seat booking vendor UI
│   └── capacity-booking-vendor/   # Capacity booking vendor UI
├── config/                        # YAML configuration files
│   ├── domains/                   # Per-domain booking rules
│   │   ├── seat_booking.yaml
│   │   ├── slot_booking.yaml
│   │   ├── capacity_booking.yaml
│   │   └── standing_event.yaml
│   ├── fraud_rules.yaml           # Fraud scoring rule definitions
│   ├── anomaly_rules.yaml         # Anomaly detection thresholds
│   └── rate_limit_defaults.yaml   # Rate limiting defaults
├── src/                           # Application source code
│   ├── gateway/                   # FastAPI routes and middleware
│   ├── engine/                    # Core booking engine & config loader
│   ├── data/                      # SQLAlchemy models and queue client
│   ├── workers/                   # Async booking & fraud workers
│   ├── fraud_scoring/             # Pre-filter and LLM scoring
│   ├── anomaly/                   # Anomaly detection background task
│   └── concurrency_controller/    # Adaptive rate-limit controller
├── tests/                         # Test suite
├── alembic.ini                    # Database migration config
├── pyproject.toml                 # Python project config & dependencies
├── .env.example                   # Environment variable template
└── README.md
```

---

## Supported Domains

| Domain | Unit | Hold Duration | Capacity Mode |
|---|---|---|---|
| `seat_booking` | Seat (e.g. `A-1`) | 15 minutes | Strict (no overbooking) |
| `slot_booking` | Time slot | Configurable | Strict |
| `capacity_booking` | Generic capacity unit | Configurable | Configurable |
| `standing_event` | Standing admission | Configurable | Configurable |

New domains can be added by creating a YAML file in `config/domains/`.

---

## Prerequisites

- **Python** 3.10 or higher
- **pip** (comes with Python)
- **Node.js** 18+ (only if rebuilding the frontend apps)
- **Git**

---

## Setup & Installation

### 1. Clone the Repository

```bash
git clone https://github.com/ThivakarSP/BookingMiddleware.git
cd BookingMiddleware
```

### 2. Create a Virtual Environment

```bash
# Windows
python -m venv venv
venv\Scripts\activate

# macOS / Linux
python -m venv venv
source venv/bin/activate
```

### 3. Install Dependencies

```bash
pip install -e ".[dev]"
```

This installs the project in editable mode along with all runtime and development dependencies:

| Package | Purpose |
|---|---|
| `fastapi` | Web framework and REST API |
| `uvicorn` | ASGI server |
| `sqlalchemy` | ORM and database access |
| `alembic` | Database migrations |
| `pydantic` | Request/response validation |
| `pyyaml` | YAML configuration parsing |
| `pytest` / `pytest-asyncio` | Test runner (dev only) |

### 4. Configure Environment Variables

```bash
cp .env.example .env
# Edit .env with your settings if needed
```

### 5. Initialise the Database

The database (`booking.db`) is auto-created on first run via SQLAlchemy. To use Alembic migrations instead:

```bash
alembic upgrade head
```

### 6. Review Domain Configuration (Optional)

Domain rules live in `config/domains/*.yaml`. Example for `seat_booking`:

```yaml
domain_name: seat_booking
unit_type: seat
hold_duration_secs: 900        # 15-minute hold window
cancellation_rule: strict_no_refunds
capacity_mode: strict
overbooking_tolerance_percent: 0.0
resource_id_regex: "^[A-Z]-[0-9]+$"
max_capacity: 1
```

---

## Running the Server

```bash
uvicorn src.gateway.api:app --reload --host 0.0.0.0 --port 8000
```

Once running, visit:

| URL | Description |
|---|---|
| `http://localhost:8000/` | Redirects to Admin Dashboard |
| `http://localhost:8000/docs` | Interactive Swagger UI |
| `http://localhost:8000/redoc` | ReDoc API documentation |
| `http://localhost:8000/apps/admin-dashboard/` | Admin monitoring UI |
| `http://localhost:8000/apps/seat-booking-vendor/` | Seat booking vendor UI |
| `http://localhost:8000/apps/capacity-booking-vendor/` | Capacity booking vendor UI |

---

## API Reference

### Core Booking Endpoints

#### `POST /bookings` — Create a Booking

Reserves a resource. If rate-limited, the request is automatically queued and returns `202 Accepted`.

**Headers:**
```
X-User-Id: <user-id>    # Optional, defaults to 'anonymous'
```

**Request Body:**
```json
{
  "domain": "seat_booking",
  "resource_id": "A-1",
  "extra_data": {}
}
```

**Responses:**

| Status | Meaning |
|---|---|
| `200 OK` | Booking created and held |
| `202 Accepted` | Rate-limited — request queued |
| `400 Bad Request` | Unknown domain or capacity error |
| `403 Forbidden` | Blocked by fraud pre-filter |

**Success Response:**
```json
{
  "booking_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "hold_expires_at": "2026-07-27T14:00:00Z"
}
```

---

#### `POST /bookings/{booking_id}/commit` — Confirm a Booking

Confirms a pending booking before its hold expires.

```bash
POST /bookings/550e8400-e29b-41d4-a716-446655440000/commit
```

**Response:**
```json
{
  "booking_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "confirmed",
  "hold_expires_at": "2026-07-27T14:00:00Z"
}
```

---

#### `POST /bookings/{booking_id}/cancel` — Cancel a Booking

Cancels a pending or confirmed booking.

```bash
POST /bookings/550e8400-e29b-41d4-a716-446655440000/cancel
```

---

#### `GET /queue/{message_id}` — Check Queue Status

Polls the status of a queued booking request (returned as `message_id` in a `202` response).

```bash
GET /queue/msg_abc123
```

**Response:**
```json
{
  "message_id": "msg_abc123",
  "status": "confirmed",
  "booking_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

---

### Admin / Monitoring Endpoints

| Endpoint | Description |
|---|---|
| `GET /admin/stats` | Aggregated booking counts per domain |
| `GET /admin/bookings` | Last 200 bookings |
| `GET /admin/rate-limits` | Current rate limit state per scope |
| `GET /admin/fraud-scores` | Last 100 fraud score records |
| `GET /admin/anomaly-alerts` | Last 100 anomaly alert records |
| `GET /admin/queue-status` | Per-domain queue depths |

---

## Configuration

### Rate Limits (`config/rate_limit_defaults.yaml`)

```yaml
window_secs: 60     # Rolling window in seconds
limits:
  global: 1000      # Total requests across all users/IPs
  per_domain: 200   # Per booking domain
  per_ip: 50        # Per client IP
  per_user: 5       # Per X-User-Id header value
```

When any limit is exceeded, requests are automatically placed in the overflow queue rather than rejected outright.

### Fraud Rules (`config/fraud_rules.yaml`)

Defines rules to `block` or `flag` incoming booking requests based on request metadata and `extra_data` fields. Flagged bookings proceed but are queued for async LLM-based deep scoring.

### Anomaly Rules (`config/anomaly_rules.yaml`)

Defines thresholds for the background anomaly detector (e.g. spike in error rates, unusual booking volume patterns).

---

## Frontend Apps

The platform serves three static frontend apps directly via FastAPI:

### Admin Dashboard (`apps/admin-dashboard/`)
Real-time monitoring dashboard showing:
- Booking stats per domain (pending / confirmed / cancelled / expired)
- Active rate limit state per scope
- Fraud score history with LLM reasoning
- Anomaly alert feed with severity levels
- Queue depth per domain

### Seat Booking Vendor (`apps/seat-booking-vendor/`)
A vendor-facing UI for making bookings against the `seat_booking` domain.

### Capacity Booking Vendor (`apps/capacity-booking-vendor/`)
A vendor-facing UI for the `capacity_booking` domain.

---

## Testing

Run the full test suite:

```bash
pytest
```

Run with verbose output:

```bash
pytest -v
```

Standalone verification scripts are also provided for manual smoke testing:

```bash
python verify_api.py       # Basic API smoke tests
python verify_queue.py     # Queue overflow and polling tests
python verify_fraud.py     # Fraud scoring pre-filter tests
python verify_anomaly.py   # Anomaly detection tests
```

---

## License

This project is for demonstration and educational purposes.
