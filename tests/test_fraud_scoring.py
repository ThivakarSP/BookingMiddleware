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


def test_forest_roundtrip_matches_sklearn(tmp_path):
    from src.fraud_scoring.ml_scorer import baseline, features, RandomForestFraudScorer
    model = baseline()
    ctx = ("seat_booking", "one", {"bulk_order": True, "quantity": 2})
    raw = model.forest.predict_proba([features(*ctx)])[:, 1:2]
    expected = model.calibrator.predict_proba(raw)[0, 1]
    file = tmp_path / "model.joblib"
    model.save(file)
    score, effects = RandomForestFraudScorer.load(file).score(*ctx)
    assert score == pytest.approx(expected)
    assert effects and len(effects) <= 4


@pytest.mark.parametrize("prob,expected,calls", [(.35, False, 0), (.75, True, 0), (.5, True, 1)])
@pytest.mark.asyncio
async def test_hybrid_boundaries(monkeypatch, prob, expected, calls):
    from unittest.mock import Mock, AsyncMock
    from src.fraud_scoring import ml_scorer
    model = Mock()
    model.score.return_value = (prob, {})
    monkeypatch.setattr(ml_scorer, "baseline", lambda: model)
    llm = Mock()
    llm.evaluate_fraud_risk = AsyncMock(return_value=(.9, ["review"]))
    result = await ml_scorer.adjudicate("seat_booking", "user", {}, llm)
    assert result[-1] is expected
    assert llm.evaluate_fraud_risk.await_count == calls


@pytest.mark.asyncio
async def test_worker_persists_forest_and_cancels(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker
    from src.data.models import Base, Booking, FraudScore
    from src.engine.booking_engine import BookingEngine
    from src.engine.config_loader import load_domain_config
    from src.workers import fraud_worker as worker

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine)
    service = BookingEngine(load_domain_config("config/domains/seat_booking.yaml"))
    with sessions.begin() as db:
        bid = service.reserve(db, "A-1", "sample").id
    msg = SimpleNamespace(payload=dict(domain="seat_booking", booking_id=str(bid), user_id="sample",
                          extra_data={"bulk_order": True}), message_id="sample", retry_count=0)
    monkeypatch.setattr(worker.queue_client_instance, "async_dequeue", AsyncMock(side_effect=[msg, asyncio.CancelledError()]))
    ack = AsyncMock()
    monkeypatch.setattr(worker.queue_client_instance, "async_ack", ack)
    with pytest.raises(asyncio.CancelledError):
        await worker.run_fraud_worker(sessions, {"seat_booking": service})
    with sessions() as db:
        result = db.scalars(select(FraudScore)).one()
        assert result.ml_score >= .75 and result.scoring_stage == "random_forest"
        assert result.llm_score is None and db.get(Booking, bid).status == "cancelled"
    ack.assert_awaited_once_with("sample")
