import pytest
from src.anomaly.feature_extractor import extract_features
from src.anomaly.detector import detect_anomalies, update_history, history_windows
from src.data.models import Booking


def make_bookings(n: int, user_prefix: str = "u", resource_prefix: str = "r") -> list:
    return [Booking(user_id=f"{user_prefix}_{i}", resource_id=f"{resource_prefix}_{i}") for i in range(n)]


def fresh_domain(name: str):
    """Remove domain from history so each test starts clean."""
    history_windows.pop(name, None)


# ── Feature extractor ─────────────────────────────────────────────────────

def test_extract_features_empty():
    f = extract_features([])
    assert f["volume"] == 0.0
    assert f["user_concentration"] == 0.0
    assert f["resource_concentration"] == 0.0
    assert f["max_user_velocity"] == 0.0


def test_extract_features_all_unique():
    bookings = make_bookings(10)
    f = extract_features(bookings)
    assert f["volume"] == 10.0
    # All distinct users → concentration = 1 - (10/10) = 0.0
    assert f["user_concentration"] == 0.0
    assert f["max_user_velocity"] == 1.0


def test_extract_features_single_user():
    bookings = [Booking(user_id="bot", resource_id=f"r_{i}") for i in range(10)]
    f = extract_features(bookings)
    # 1 distinct user out of 10 → concentration = 1 - (1/10) = 0.9
    assert f["user_concentration"] == pytest.approx(0.9)
    assert f["max_user_velocity"] == 10.0


def test_extract_features_single_resource():
    bookings = [Booking(user_id=f"u_{i}", resource_id="HOT_SEAT") for i in range(8)]
    f = extract_features(bookings)
    assert f["resource_concentration"] == pytest.approx(1.0)


# ── Anomaly detector ──────────────────────────────────────────────────────

def test_no_alert_during_warmup():
    domain = "test_warmup"
    fresh_domain(domain)
    # Only 3 buckets — below warmup threshold of 5
    for i in range(3):
        bookings = make_bookings(5, f"u{i}")
        features = extract_features(bookings)
        update_history(domain, features)
    # Spike — but warmup not complete, should produce no alerts
    spike = make_bookings(50, "spike")
    alerts = detect_anomalies(domain, extract_features(spike))
    assert alerts == []


def test_volume_spike_detected():
    domain = "test_volume_spike"
    fresh_domain(domain)
    # Build stable baseline of 10 buckets with ~10 bookings each
    for i in range(10):
        bookings = make_bookings(10, f"u{i}")
        features = extract_features(bookings)
        update_history(domain, features)
    # Spike: 80 bookings — well above mean+3σ
    spike_bookings = make_bookings(80, "spike")
    alerts = detect_anomalies(domain, extract_features(spike_bookings))
    types = [a["anomaly_type"] for a in alerts]
    assert "volume_spike" in types


def test_bot_velocity_detected():
    domain = "test_bot_velocity"
    fresh_domain(domain)
    # Baseline: 10 buckets, all unique users (max_user_velocity = 1)
    for i in range(10):
        bookings = make_bookings(12, f"u{i}")
        features = extract_features(bookings)
        update_history(domain, features)
    # Bot: 1 user makes 20 bookings
    bot_bookings = [Booking(user_id="bot_99", resource_id=f"r_{i}") for i in range(20)]
    alerts = detect_anomalies(domain, extract_features(bot_bookings))
    types = [a["anomaly_type"] for a in alerts]
    assert "max_user_velocity_spike" in types


def test_drop_not_detected_as_spike():
    domain = "test_drop"
    fresh_domain(domain)
    for i in range(10):
        bookings = make_bookings(20, f"u{i}")
        features = extract_features(bookings)
        update_history(domain, features)
    # Drop: only 2 bookings — should NOT trigger volume_spike
    drop_bookings = make_bookings(2, "drop")
    alerts = detect_anomalies(domain, extract_features(drop_bookings))
    types = [a["anomaly_type"] for a in alerts]
    assert "volume_spike" not in types


def test_no_alert_below_min_threshold():
    domain = "test_min_threshold"
    fresh_domain(domain)
    # Build baseline
    for i in range(10):
        bookings = make_bookings(15, f"u{i}")
        features = extract_features(bookings)
        update_history(domain, features)
    # Volume of 3 — below min_volume threshold of 10, should not alert
    small = make_bookings(3, "small")
    alerts = detect_anomalies(domain, extract_features(small))
    assert alerts == []
