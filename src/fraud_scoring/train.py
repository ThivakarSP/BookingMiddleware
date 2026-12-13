"""Reproduce the synthetic baseline with python -m src.fraud_scoring.train."""
import random
from src.fraud_scoring.ml_scorer import RandomForestFraudScorer


def samples(seed=104, count=6000):
    rng = random.Random(seed)
    for i in range(count):
        domain = rng.choice(["seat_booking", "hotel_booking", "standing_event"])
        user = rng.choice(["anonymous", "scammer_99", f"synthetic_{i}", f"customer_{i}"])
        bulk = rng.random() < .25
        ratio = rng.choice([.05, .15, .5, 1., 3.])
        quantity = rng.choice([1, 1, 2, 3, 6, 10])
        hour = rng.randrange(24)
        velocity = rng.random() < .15
        flags = ["high_velocity"] if velocity else []
        if 1 <= hour < 4:
            flags.append("odd_hour")
        extra = dict(bulk_order=bulk, quantity=quantity, distance_km=10,
                     travel_time_mins=10*ratio, resource_id=f"R-{i}", _hour=hour, _auto_flags=flags)
        # Simulated outcomes, independent random draws conditional on observable risk factors.
        risk = min(.98, .015 + .87*(user == "scammer_99" or ratio < .1 or bulk)
                   + .32*(quantity > 5) + .25*velocity + .17*(ratio < .3))
        yield (domain, user, extra), int(rng.random() < risk)


if __name__ == "__main__":
    contexts, labels = zip(*samples())
    RandomForestFraudScorer().train(contexts, labels).save()
