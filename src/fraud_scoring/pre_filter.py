import yaml
import os
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Optional

config_path = os.path.join(os.path.dirname(__file__), '../../config/fraud_rules.yaml')
with open(config_path, 'r') as f:
    RULES = yaml.safe_load(f)

# In-memory velocity tracker: user_id -> list of timestamps
_velocity: Dict[str, list] = {}
_VELOCITY_WINDOW_SECS = 60
_VELOCITY_FLAG_THRESHOLD = 3   # flag if same user books 3+ times in 60s
_VELOCITY_BLOCK_THRESHOLD = 8  # block if same user books 8+ times in 60s


def _utc_now(now: Optional[datetime] = None) -> datetime:
    ref = now if now is not None else datetime.now(timezone.utc)
    if ref.tzinfo is None:
        return ref.replace(tzinfo=timezone.utc)
    return ref.astimezone(timezone.utc)


def _check_velocity(user_id: str, now: Optional[datetime] = None) -> str:
    """Track booking rate per user. Returns 'block', 'flag', or 'pass'."""
    now_ts = _utc_now(now).timestamp()
    timestamps = _velocity.get(user_id, [])

    # Keep only timestamps within the window
    timestamps = [t for t in timestamps if now_ts - t < _VELOCITY_WINDOW_SECS]
    timestamps.append(now_ts)
    _velocity[user_id] = timestamps

    count = len(timestamps)
    if count >= _VELOCITY_BLOCK_THRESHOLD:
        return 'block'
    if count >= _VELOCITY_FLAG_THRESHOLD:
        return 'flag'
    return 'pass'


def _check_impossible_travel(extra: Dict[str, Any]) -> Optional[str]:
    travel_time = extra.get('travel_time_mins')
    distance    = extra.get('distance_km')
    if travel_time is not None and distance is not None and float(distance) > 0:
        ratio = float(travel_time) / float(distance)
        if ratio < RULES['pre_filter']['impossible_travel_threshold']:
            return 'block'
    return None


def _check_odd_hour(
    extra: Optional[Dict[str, Any]] = None,
    now: Optional[datetime] = None,
) -> Optional[str]:
    """Flag bookings made during configured local/UTC odd hours (default 1AM-4AM)."""
    ref_utc = _utc_now(now)
    tz_offset_mins = (extra or {}).get('tz_offset_mins')
    if tz_offset_mins is not None:
        ref_local = ref_utc + timedelta(minutes=float(tz_offset_mins))
        hour = ref_local.hour
    else:
        hour = ref_utc.hour

    odd_range = RULES.get('pre_filter', {}).get('odd_hour_range', [1, 4])
    start_h, end_h = int(odd_range[0]), int(odd_range[1])
    if start_h <= end_h:
        is_odd = start_h <= hour < end_h
    else:
        is_odd = hour >= start_h or hour < end_h

    if is_odd:
        return 'flag'
    return None


def _check_bulk_resource(extra: Dict[str, Any]) -> Optional[str]:
    """Flag if extra_data signals a bulk/bot pattern."""
    if extra.get('bulk_order') is True:
        return 'flag'
    quantity = extra.get('quantity', 1)
    if isinstance(quantity, (int, float)) and quantity > 5:
        return 'flag'
    return None


def evaluate_pre_filter(
    user_id: str,
    extra_data: Optional[Dict[str, Any]],
    now: Optional[datetime] = None,
) -> str:
    """
    Returns 'pass', 'flag', or 'block'.

    Decision is made entirely server-side — clients should NOT send
    'is_suspicious' to influence this outcome.
    """
    extra = extra_data if extra_data is not None else {}

    extra.pop("_auto_flags", None)
    extra["_hour"] = _utc_now(now).hour

    # 1. Blacklist check
    if user_id in RULES['pre_filter']['blacklisted_users']:
        return 'block'

    # 2. Impossible travel
    result = _check_impossible_travel(extra)
    if result == 'block':
        return 'block'

    # 3. Booking velocity (bot/scalper detection)
    velocity_result = _check_velocity(user_id, now=now)
    if velocity_result == 'block':
        return 'block'

    # Collect flag signals — if any trigger, send to LLM
    flags = []

    if velocity_result == 'flag':
        flags.append('high_velocity')

    if _check_odd_hour(extra, now=now) == 'flag':
        flags.append('odd_hour')

    if _check_bulk_resource(extra) == 'flag':
        flags.append('bulk_order')

    # Impossible travel that didn't block (borderline ratio)
    travel_time = extra.get('travel_time_mins')
    distance    = extra.get('distance_km')
    if travel_time is not None and distance is not None and float(distance) > 0:
        ratio = float(travel_time) / float(distance)
        threshold = RULES['pre_filter']['impossible_travel_threshold']
        if threshold <= ratio < threshold * 3:   # borderline — flag not block
            flags.append('suspicious_travel')

    if flags:
        # Attach detected signals to extra_data so LLM has context
        extra['_auto_flags'] = flags
        return 'flag'

    return 'pass'
