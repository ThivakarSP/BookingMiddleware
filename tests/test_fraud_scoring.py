from datetime import datetime, timezone
import pytest
from src.fraud_scoring.pre_filter import evaluate_pre_filter

DAYTIME_UTC = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
ODD_HOUR_UTC = datetime(2026, 12, 13, 2, 0, tzinfo=timezone.utc)


def test_blacklisted_user_is_blocked():
    assert evaluate_pre_filter("scammer_99", {}, now=DAYTIME_UTC) == "block"
    assert evaluate_pre_filter("bot_user", {}, now=DAYTIME_UTC) == "block"


def test_impossible_travel_is_blocked():
    # 1 min / 100 km = 0.01 ratio, below threshold of 0.1
    result = evaluate_pre_filter(
        "travel_test_user_1",
        {"travel_time_mins": 1, "distance_km": 100},
        now=DAYTIME_UTC,
    )
    assert result == "block"


def test_normal_travel_passes():
    # 30 min / 10 km = 3.0 ratio, well above threshold
    result = evaluate_pre_filter(
        "travel_test_user_2",
        {"travel_time_mins": 30, "distance_km": 10},
        now=DAYTIME_UTC,
    )
    assert result == "pass"


def test_bulk_order_is_flagged():
    result = evaluate_pre_filter("bulk_test_user_1", {"bulk_order": True}, now=DAYTIME_UTC)
    assert result == "flag"


def test_high_quantity_is_flagged():
    result = evaluate_pre_filter("quantity_test_user_1", {"quantity": 10}, now=DAYTIME_UTC)
    assert result == "flag"


def test_clean_request_passes():
    result = evaluate_pre_filter("clean_user_unique_xyz_99", {}, now=DAYTIME_UTC)
    assert result == "pass"


def test_borderline_travel_is_flagged():
    # ratio = 0.15, between threshold (0.1) and threshold*3 (0.3) -> flag
    result = evaluate_pre_filter(
        "borderline_test_user_1",
        {"travel_time_mins": 15, "distance_km": 100},
        now=DAYTIME_UTC,
    )
    assert result == "flag"


def test_odd_hour_is_flagged():
    extra = {}
    result = evaluate_pre_filter("odd_hour_user_1", extra, now=ODD_HOUR_UTC)
    assert result == "flag"
    assert "odd_hour" in extra.get("_auto_flags", [])


def test_tz_offset_mins_adjusts_odd_hour():
    # 02:00 UTC + 600 mins (UTC+10) = 12:00 local -> pass
    result_day_local = evaluate_pre_filter(
        "tz_user_1", {"tz_offset_mins": 600}, now=ODD_HOUR_UTC
    )
    assert result_day_local == "pass"

    # 12:00 UTC - 600 mins (UTC-10) = 02:00 local -> flag
    extra_night = {"tz_offset_mins": -600}
    result_night_local = evaluate_pre_filter("tz_user_2", extra_night, now=DAYTIME_UTC)
    assert result_night_local == "flag"
    assert "odd_hour" in extra_night.get("_auto_flags", [])
