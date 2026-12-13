"""Process-local Prometheus registry. Scrapes only read in-memory observations."""
from datetime import datetime, timezone

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram
from sqlalchemy import event, func, inspect, select
from sqlalchemy.orm import Session

from src.data.models import Booking, FraudScore

REGISTRY = CollectorRegistry()
HTTP = Counter("http_requests_total", "HTTP responses", ["method", "route", "status_code"], registry=REGISTRY)
LATENCY = Histogram("http_request_duration_seconds", "Time to response headers", ["method", "route"], registry=REGISTRY)
BOOKINGS = Counter("bookings_total", "Committed booking status transitions", ["domain", "booking_type", "status"], registry=REGISTRY)
HOLDS = Gauge("active_holds", "Unexpired pending booking rows at last sweep", ["domain"], registry=REGISTRY)
LIMIT = Gauge("rate_limit_current", "Last observed limit per window", ["scope", "scope_key"], registry=REGISTRY)
REJECTED = Counter("rate_limit_rejections_total", "Requests exceeding their window", ["scope", "domain"], registry=REGISTRY)
DEPTH = Gauge("queue_depth", "Ready messages at last RabbitMQ queue declaration", ["domain"], registry=REGISTRY)
PROCESSED = Counter("queue_processed_total", "Worker delivery outcomes", ["domain", "outcome"], registry=REGISTRY)
UTIL = Gauge("worker_utilization_percent", "Percentage of registered booking workers currently busy", registry=REGISTRY)
FRAUD = Counter("fraud_evaluations_total", "Committed fraud decisions", ["stage", "outcome"], registry=REGISTRY)
ALERTS = Counter("anomaly_alerts_total", "Committed anomaly alerts", ["domain", "severity"], registry=REGISTRY)
domain_types = {}


def pending_metrics(session):
    tx = session.get_nested_transaction() or session.get_transaction()
    return session.info.setdefault("prometheus_events", {}).setdefault(tx, [])


@event.listens_for(Session, "after_flush")
def observe_changes(session, _):
    for obj in session.new.union(session.dirty):
        if isinstance(obj, Booking) and inspect(obj).attrs.status.history.has_changes():
            pending_metrics(session).append((BOOKINGS, (obj.domain, domain_types.get(obj.domain, "unknown"), obj.status)))
        elif isinstance(obj, FraudScore) and obj in session.new:
            outcome = (obj.ml_details or {}).get("decision") or obj.pre_filter_result
            pending_metrics(session).append((FRAUD, (obj.scoring_stage or "rules", outcome)))



@event.listens_for(Session, "after_commit")
def publish(session):
    batches = session.info.get("prometheus_events", {})
    nested = session.get_nested_transaction()
    events = batches.pop(nested or session.get_transaction(), [])
    if nested:
        batches.setdefault(nested.parent, []).extend(events)
    else:
        for counter, labels in events:
            counter.labels(*labels).inc()


@event.listens_for(Session, "after_soft_rollback")
def discard(session, transaction):
    session.info.get("prometheus_events", {}).pop(transaction, None)


def sample_holds(session):
    counts = dict(session.execute(select(Booking.domain, func.count()).where(
        Booking.status == "pending", Booking.hold_expires_at > datetime.now(timezone.utc)
    ).group_by(Booking.domain)).all())
    for domain in domain_types.keys() | counts.keys():
        HOLDS.labels(domain).set(counts.get(domain, 0))
