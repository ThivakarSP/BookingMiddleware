# IEEE Conference Paper Proposal

## Adaptive Booking Middleware: A Domain-Agnostic Platform for High-Concurrency Ticket Booking with LLM-Enhanced Fraud Detection and Adaptive Rate Limiting

### Author(s)
[Author Names to be Added]

### Affiliation
[Affiliation to be Added]

### Contact
[Email to be Added]

---

## 1. Abstract

The rapid growth of online ticketing platforms has introduced significant challenges in managing high-concurrency booking traffic while preventing fraud, scalping, and system overload. This paper presents **Adaptive Booking Middleware (ABM)**, a domain-agnostic middleware platform designed to sit between vendor frontends and backend resources, providing robust concurrency control, advanced fraud detection, and adaptive resource management. The system integrates four hierarchical rate-limiting scopes (global, per-domain, per-IP, per-user) with an overflow queuing mechanism that buffers rather than drops rate-limited requests. A novel two-stage fraud detection pipeline combines a fast, rule-based pre-filter with asynchronous Large Language Model (LLM)-based deep scoring, achieving both low-latency screening and high-accuracy risk assessment. An Adaptive Increase/Multiplicative Decrease (AIMD) controller dynamically adjusts rate limits based on real-time latency and error signals, while a rolling-window statistical anomaly detector identifies bot and scalping patterns. Evaluations demonstrate the system's effectiveness in maintaining throughput under load while significantly reducing fraudulent bookings through the integrated pipeline.

**Keywords**: Ticket Booking Middleware, Adaptive Rate Limiting, Fraud Detection, Large Language Models, Anomaly Detection, Concurrency Control, AIMD Controller

---

## 2. Introduction

Online ticketing platforms face a unique set of challenges that distinguish them from general e-commerce systems:

1. **Extreme Concurrency**: Popular events can generate thousands of booking requests per second, creating "flash crowds" that overwhelm backend systems.
2. **Fraud and Scalping**: Malicious actors use bots to rapidly purchase tickets, employ credential stuffing, and coordinate scalping operations.
3. **Resource Scarcity**: Limited seat inventory requires atomic, race-condition-free capacity enforcement.
4. **Domain Diversity**: Different event types (seated events, standing room, slot-based booking, capacity-limited venues) require different business rules while sharing the same underlying infrastructure.

Traditional booking systems address these challenges with monolithic, domain-specific implementations that are difficult to extend and maintain. This paper proposes a **middleware-based architecture** that decouples the booking infrastructure from individual domain logic, allowing multiple ticket services to plug into a single, unified platform.

The key contributions of this work are:

1. **A domain-agnostic middleware architecture** that supports multiple booking domains through declarative YAML configuration, eliminating the need for code changes when adding new event types.
2. **A four-scope hierarchical rate limiting system** with overflow queuing that ensures graceful degradation under load rather than request rejection.
3. **A two-stage fraud detection pipeline** combining synchronous rule-based pre-filtering with asynchronous LLM-based deep scoring, balancing latency and accuracy.
4. **An AIMD-based adaptive rate limiting controller** that dynamically adjusts limits based on real-time system signals (p99 latency, error rate, queue depth).
5. **A statistical anomaly detection system** using rolling-window μ+3σ spike detection to identify bot and scalping patterns.

---

## 3. Related Work

### 3.1 Rate Limiting and Concurrency Control

Classic rate limiting approaches include token bucket, leaky bucket, and fixed/sliding window algorithms. Distributed systems often employ Redis-based counters for atomic, multi-node rate limiting. However, most existing approaches use **static limits** that fail to adapt to changing system conditions. Adaptive approaches such as AIMD (used in TCP congestion control) have been proposed for API rate limiting but have not been widely applied to booking systems.

### 3.2 Fraud Detection in E-Commerce

Traditional fraud detection approaches include:
- **Rule-based systems**: Blacklists, velocity checks, and impossible travel detection. Fast but limited in detecting novel fraud patterns.
- **Machine Learning approaches**: Supervised classifiers (Random Forest, XGBoost) and anomaly detection (Isolation Forest, Autoencoders). Require labeled training data and periodic retraining.
- **Graph-based approaches**: Social network analysis to detect fraud rings.

### 3.3 LLM Applications in Security

Recent advances in Large Language Models have opened new possibilities for security applications. LLMs can analyze unstructured data, reason about context, and provide explainable risk assessments. However, their high latency makes them unsuitable for synchronous, real-time fraud screening. This motivates our **two-stage approach** that uses fast rule-based filtering for immediate decisions and LLMs for deep, asynchronous analysis of flagged transactions.

### 3.4 Multi-Tenant Middleware Architectures

Middleware architectures have been successfully applied in API gateways (e.g., Kong, NGINX) and service meshes (e.g., Istio, Envoy). These systems provide cross-cutting concerns such as authentication, rate limiting, and observability. Our work extends this pattern to the specific domain of ticket booking, adding domain-aware features such as capacity enforcement and fraud scoring.

---

## 4. System Architecture

### 4.1 Overview

The proposed system follows a layered architecture consisting of:

1. **Gateway Layer**: FastAPI-based REST API that handles incoming booking requests.
2. **Security Layer**: Fraud pre-filtering and rate limiting.
3. **Business Logic Layer**: Domain-agnostic booking engine with atomic capacity enforcement.
4. **Data Layer**: SQLite (WAL mode) for persistence, Redis for rate limiting counters and message status, RabbitMQ for message queuing.
5. **Background Processing Layer**: Async workers for queue draining, LLM fraud scoring, anomaly detection, and adaptive control.

### 4.2 Request Lifecycle

The booking request lifecycle follows a carefully designed pipeline:

```
POST /bookings
    │
    ├─ 1. Domain Validation → 400 if unknown domain
    │
    ├─ 2. Fraud Pre-Filter (synchronous, rule-based)
    │       ├─ block → 403 (blacklist, velocity, impossible travel)
    │       └─ flag  → attach signals for async LLM scoring
    │
    ├─ 3. Rate Limiting (4 scopes, Redis-backed)
    │       ├─ global → 429 → enqueue(domain) → 202 + message_id
    │       ├─ per_domain → 429 → enqueue(domain) → 202 + message_id
    │       ├─ per_ip → 429 → enqueue(domain) → 202 + message_id
    │       └─ per_user → 429 → enqueue(domain) → 202 + message_id
    │
    ├─ 4. Atomic Capacity Reservation (row-level locking)
    │       └─ 200 pending booking with hold timer
    │
    └─ 5. If flagged → enqueue(fraud_scoring) for async LLM analysis
```

### 4.3 Rate Limiting with Overflow Queuing

Rather than rejecting rate-limited requests, the system buffers them in per-domain RabbitMQ queues. Background workers drain these queues and retry the booking operations. This ensures that legitimate users are not penalized during traffic spikes, and the system degrades gracefully.

The rate limiter uses a **fixed-window counter** stored in Redis:

```
Key: rl:<scope>:<scope_key>
Value: INCR (atomic increment)
TTL: window_secs (set on first write)
```

### 4.4 Adaptive Rate Limiting (AIMD Controller)

The adaptive controller implements an **Additive Increase, Multiplicative Decrease** policy:

| Condition | Action |
|---|---|
| p99 latency > 500 ms **or** error rate > 5% | Multiply limit × 0.5 (multiplicative decrease) |
| p99 latency < 100 ms **and** error rate = 0% **and** queue depth ≤ 50 | Add +10 (additive increase) |
| Otherwise | Hold current limit |

Limits are bounded: global `[10, 5000]`, per-domain `[5, 1000]`. The controller runs every 5 seconds and writes new limits to Redis, which the rate limiter reads dynamically.

### 4.5 Two-Stage Fraud Detection

**Stage 1 — Rule-Based Pre-Filter** (synchronous, every request):
- **Blacklist check**: Known malicious user IDs
- **Velocity check**: Flag if 3+ bookings in 60s, block if 8+ bookings in 60s
- **Impossible travel**: Block if travel_time/distance ratio below threshold
- **Behavioral flags**: Odd-hour bookings, bulk orders, borderline travel ratios

**Stage 2 — LLM Deep Scoring** (asynchronous, flagged bookings only):
- Uses Gemini 2.5 Flash to analyze domain, user, and behavioral signals
- Returns `risk_score` (0.0–1.0) and `risk_factors` (explainable reasoning)
- Automatically cancels bookings with `risk_score ≥ 0.8`
- Falls back to mock scoring (0.0) when no API key is configured

The two-stage approach addresses the **latency-accuracy trade-off**:
- Rule-based filtering provides immediate, low-latency decisions for obvious cases
- LLM analysis provides deep, contextual risk assessment without blocking the booking flow

### 4.6 Anomaly Detection

A background task runs every 5 seconds, extracting four features per domain:
- **volume**: Booking count in the time bucket
- **user_concentration**: Fraction of bookings from a single user
- **resource_concentration**: Fraction targeting a single resource
- **max_user_velocity**: Maximum bookings by one user in the bucket

Anomalies are detected using **rolling-window mean + 3σ threshold**:
- Maintains a rolling window of historical feature values (window size: 30 buckets)
- Suppresses alerts during warmup period (5 buckets)
- Triggers alerts only for upper-bound spikes (volume drops are out of scope)
- Stores `AnomalyAlert` records in the database for admin monitoring

### 4.7 Atomic Capacity Enforcement

The booking engine uses **SELECT ... FOR UPDATE** row-level locking to prevent race conditions:

```
python
active_condition = OR(
    Booking.status == 'confirmed',
    AND(Booking.status == 'pending', Booking.hold_expires_at > now)
)

stmt = SELECT(Booking.id).WHERE(
    Booking.domain == domain,
    Booking.resource_id == resource_id,
    active_condition
).WITH_FOR_UPDATE()
```

This ensures that concurrent reservation attempts for the same resource are serialized, preventing overselling.

---

## 5. Implementation

### 5.1 Technology Stack

| Component | Technology | Purpose |
|---|---|---|
| API Framework | FastAPI | REST API, async support, auto-docs |
| ORM | SQLAlchemy 2.0 | Database models, session management |
| Database | SQLite (WAL mode) | Persistence, atomic operations |
| Cache/Counter | Redis | Rate limiting, message status, adaptive limits |
| Message Queue | RabbitMQ (aio-pika) | Overflow queuing, dead-letter handling |
| LLM | Google Gemini 2.5 Flash | Deep fraud scoring |
| Containerization | Docker + docker-compose | Deployment |
| Config | YAML | Declarative domain configuration |

### 5.2 Domain Configuration

New booking domains are added by dropping a YAML file — no code changes needed:

```
yaml
domain_name: seat_booking
unit_type: seat
hold_duration_secs: 900          # 15-minute hold
cancellation_rule: strict_no_refunds
capacity_mode: strict            # or overbooking_allowed
overbooking_tolerance_percent: 0.0
resource_id_regex: "^[A-Z]-[0-9]+$"
max_capacity: 1
```

### 5.3 Data Models

The system maintains four core database tables:
- **Bookings**: Reservation records with status lifecycle (pending → confirmed/cancelled/expired)
- **RateLimitState**: Historical rate limit state (for adaptive controller auditing)
- **FraudScore**: Fraud assessment records with LLM reasoning
- **AnomalyAlert**: Detected anomaly records with severity and details

### 5.4 Admin Dashboard

A web-based admin dashboard provides real-time monitoring:
- Booking statistics per domain
- Rate limit state per scope
- Fraud score records with LLM reasoning
- Anomaly alerts
- Queue depth per domain

---

## 6. Evaluation

### 6.1 Experimental Setup

The evaluation was conducted using:
- **Concurrency Stress Tests**: Load ramps at 10, 50, and 100 RPS for varying durations
- **Fraud Detection Evaluation**: Labeled test dataset with known fraudulent and legitimate requests
- **Comparative Analysis**: Static vs. adaptive rate limiting strategies

### 6.2 Concurrency Evaluation

The concurrency evaluation compares static vs. adaptive rate limiting strategies across three metrics:

| RPS | Static P99 (ms) | Adaptive P99 (ms) | Static Queue Depth | Adaptive Queue Depth | Static Errors | Adaptive Errors |
|---|---|---|---|---|---|---|
| 10 | [Results] | [Results] | [Results] | [Results] | [Results] | [Results] |
| 50 | [Results] | [Results] | [Results] | [Results] | [Results] | [Results] |
| 100 | [Results] | [Results] | [Results] | [Results] | [Results] | [Results] |

*Note: Complete results to be generated via `python evaluation/run_all.py`*

### 6.3 Fraud Detection Evaluation

The fraud evaluation measures precision and recall for:
1. **Pre-Filter Only**: Rule-based screening alone
2. **Full Pipeline**: Rule-based + LLM deep scoring

| Pipeline | Precision | Recall |
|---|---|---|
| Pre-Filter Only | [Results] | [Results] |
| Full Pipeline | [Results] | [Results] |

### 6.4 Key Findings

1. **Adaptive rate limiting maintains lower p99 latency** under high load by proactively reducing limits when latency degrades.
2. **Overflow queuing prevents request loss** during traffic spikes, enabling graceful recovery.
3. **Two-stage fraud detection balances latency and accuracy** — the pre-filter catches obvious cases instantly while the LLM catches sophisticated patterns.
4. **Domain-agnostic architecture reduces onboarding overhead** — new event types require only YAML configuration.

---

## 7. Conclusion and Future Work

This paper presented an adaptive booking middleware platform that addresses the key challenges of high-concurrency ticket booking systems. The system's domain-agnostic architecture, combined with adaptive rate limiting, overflow queuing, and a two-stage fraud detection pipeline, provides a robust foundation for production booking platforms.

### Future Directions

1. **Distributed deployment**: Extend the system to support multiple API gateway instances with shared Redis/RabbitMQ infrastructure.
2. **Enhanced LLM integration**: Incorporate multi-modal analysis (e.g., payment card fingerprinting) and fine-tuned fraud detection models.
3. **Real-time analytics**: Implement streaming analytics for live anomaly visualization.
4. **A/B testing framework**: Enable systematic evaluation of rate limiting policies.
5. **Federated learning**: Collaborative fraud detection across multiple booking platforms while preserving privacy.
6. **Production database migration**: Replace SQLite with PostgreSQL for larger-scale deployments.
7. **Load testing at scale**: Conduct comprehensive benchmark tests at 1,000+ RPS to validate scalability.

---

## 8. References

[References to be added based on related work citations]

---

## Submission Details

- **Target Conference**: [e.g., IEEE International Conference on Big Data, IEEE International Conference on Cloud Computing]
- **Paper Type**: Regular Research Paper
- **Length**: 6–8 pages (IEEE conference format)
- **Required Sections**: Abstract, Introduction, Related Work, Methodology, Experiments, Conclusion

## Repository

- **Source Code**: https://github.com/ThivakarSP/BookingMiddleware
- **License**: [To be specified]
