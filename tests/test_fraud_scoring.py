import pytest
from src.fraud_scoring.pre_filter import evaluate_pre_filter


def test_blacklisted_user_is_blocked():
    assert evaluate_pre_filter("scammer_99", {}) == "block"
    assert evaluate_pre_filter("bot_user", {}) == "block"


def test_impossible_travel_is_blocked():
    # 1 min / 100 km = 0.01 ratio, below threshold of 0.1
    result = evaluate_pre_filter("travel_test_user_1", {"travel_time_mins": 1, "distance_km": 100})
    assert result == "block"


def test_normal_travel_passes():
    # 30 min / 10 km = 3.0 ratio, well above threshold
    result = evaluate_pre_filter("travel_test_user_2", {"travel_time_mins": 30, "distance_km": 10})
    assert result == "pass"


def test_bulk_order_is_flagged():
    result = evaluate_pre_filter("bulk_test_user_1", {"bulk_order": True})
    assert result == "flag"


def test_high_quantity_is_flagged():
    result = evaluate_pre_filter("quantity_test_user_1", {"quantity": 10})
    assert result == "flag"


def test_clean_request_passes():
    result = evaluate_pre_filter("clean_user_unique_xyz_99", {})
    assert result == "pass"


def test_borderline_travel_is_flagged():
    # ratio = 0.15, between threshold (0.1) and threshold*3 (0.3) -> flag
    result = evaluate_pre_filter("borderline_test_user_1", {"travel_time_mins": 15, "distance_km": 100})
    assert result == "flag"
