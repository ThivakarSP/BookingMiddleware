import yaml
import os
from datetime import datetime, timezone
from typing import Dict, Any, Optional

config_path = os.path.join(os.path.dirname(__file__), '../../config/fraud_rules.yaml')
with open(config_path, 'r') as f:
    RULES = yaml.safe_load(f)

# In-memory velocity tracker: user_id -> list of timestamps
_velocity: Dict[str, list] = {}
_VELOCITY_WINDOW_SECS = 60
_VELOCITY_FLAG_THRESHOLD = 3   # flag if same user books 3+ times in 60s
_VELOCITY_BLOCK_THRESHOLD = 8  # block if same user books 8+ times in 60s


def _check_velocity(user_id: str) -> str:
    """Track booking rate per user. Returns 'block', 'flag', or 'pass'."""
    now = datetime.now(timezone.utc).timestamp()
    timestamps = _velocity.get(user_id, [])

    # Keep only timestamps within the window
    timestamps = [t for t in timestamps if now - t < _VELOCITY_WINDOW_SECS]
    timestamps.append(now)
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


def _check_odd_hour() -> Optional[str]:
    """Flag bookings made between 1AM and 4AM UTC — unusual for legitimate users."""
    hour = datetime.now(timezone.utc).hour
    if 1 <= hour < 4:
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


def evaluate_pre_filter(user_id: str,
                        extra_data: Optional[Dict[str, Any]]) -> str:
    """
    Returns 'pass', 'flag', or 'block'.

    Decision is made entirely server-side — clients should NOT send
    'is_suspicious' to influence this outcome.
    """
    extra = extra_data or {}

    # 1. Blacklist check
    if user_id in RULES['pre_filter']['blacklisted_users']:
        return 'block'

    # 2. Impossible travel
    result = _check_impossible_travel(extra)
    if result == 'block':
        return 'block'

    # 3. Booking velocity (bot/scalper detection)
    velocity_result = _check_velocity(user_id)
    if velocity_result == 'block':
        return 'block'

    # Collect flag signals — if any trigger, send to LLM
    flags = []

    if velocity_result == 'flag':
        flags.append('high_velocity')

    if _check_odd_hour() == 'flag':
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
