"""
Generates synthetic booking request payloads for load testing.
Produces a mix of normal, high-velocity, and fraud-signal requests
across all 4 domains.
"""
import random
import string


DOMAINS = [
    ("seat_booking",     lambda i: f"{random.choice('ABCDEFGH')}-{random.randint(1,12)}"),
    ("capacity_booking", lambda i: random.choice(["VIP_AREA_1", "GENERAL_ADMIT_1", "PREMIUM_ZONE"])),
    ("standing_event",   lambda i: random.choice(["VIP", "GENERAL", "EARLYBIRD"])),
    ("slot_booking",     lambda i: f"2024-06-{random.randint(10,28):02d}T{random.randint(9,17):02d}:{random.choice(['00','30'])}"),
]


def normal_request(user_index: int) -> dict:
    domain, res_fn = random.choice(DOMAINS)
    return {
        "domain": domain,
        "resource_id": res_fn(user_index),
        "extra_data": {"travel_time_mins": 30, "distance_km": 10},
        "user_id": f"load_user_{user_index}",
    }


def burst_request(bot_id: int) -> dict:
    """Same user hammering the same resource — triggers velocity flag."""
    return {
        "domain": "seat_booking",
        "resource_id": "A-1",
        "extra_data": {},
        "user_id": f"bot_{bot_id}",
    }


def fraud_request(user_index: int) -> dict:
    """Impossible travel — triggers pre-filter block."""
    return {
        "domain": "seat_booking",
        "resource_id": f"B-{random.randint(1,12)}",
        "extra_data": {"travel_time_mins": 1, "distance_km": 500},
        "user_id": f"fraud_user_{user_index}",
    }


def generate_mixed_load(total: int, fraud_pct: float = 0.1, burst_pct: float = 0.1) -> list:
    """
    Returns a list of request dicts.
    fraud_pct  — fraction that are impossible-travel fraud attempts
    burst_pct  — fraction that are bot-burst requests (same user, same seat)
    """
    requests = []
    n_fraud = int(total * fraud_pct)
    n_burst = int(total * burst_pct)
    n_normal = total - n_fraud - n_burst

    for i in range(n_normal):
        requests.append(normal_request(i))
    for i in range(n_fraud):
        requests.append(fraud_request(i))
    for i in range(n_burst):
        requests.append(burst_request(i % 3))   # 3 bot users

    random.shuffle(requests)
    return requests


if __name__ == "__main__":
    load = generate_mixed_load(100)
    normal  = sum(1 for r in load if r["user_id"].startswith("load_"))
    fraud   = sum(1 for r in load if r["user_id"].startswith("fraud_"))
    burst   = sum(1 for r in load if r["user_id"].startswith("bot_"))
    print(f"Generated {len(load)} requests: {normal} normal, {fraud} fraud, {burst} burst")
