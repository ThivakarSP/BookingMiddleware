"""Local fraud scoring. Load only the trusted artifact shipped with the application."""
import math
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split

from src.fraud_scoring.pre_filter import RULES

ARTIFACT = Path(__file__).with_name("baseline.joblib")
NAMES = ("quantity", "bulk", "travel_ratio", "velocity", "odd_hour", "hour",
         "blacklisted", "anonymous", "hotel", "inventory", "resource_present")


def features(domain, user_id, extra):
    flags = extra.get("_auto_flags", ())
    distance = float(extra.get("distance_km") or 0)
    minutes = extra.get("travel_time_mins")
    ratio = float(minutes) / distance if distance > 0 and minutes is not None else 1.
    return (float(extra.get("quantity") or 1), float(extra.get("bulk_order") is True),
            ratio, float("high_velocity" in flags), float("odd_hour" in flags),
            float(extra.get("_hour", 12)), float(user_id in RULES["pre_filter"]["blacklisted_users"]),
            float(user_id == "anonymous"), float(domain == "hotel_booking"),
            float(domain == "standing_event"), float(bool(extra.get("resource_id"))))


class RandomForestFraudScorer:
    def train(self, contexts, labels):
        x = [features(*ctx) for ctx in contexts]
        train, calibration, y, held = train_test_split(x, labels, stratify=labels,
                                                       random_state=42, test_size=.25)
        self.forest = RandomForestClassifier(n_estimators=32, max_depth=6,
                                            min_samples_leaf=6, random_state=42).fit(train, y)
        self.calibrator = LogisticRegression(C=20).fit(self.forest.predict_proba(calibration)[:, 1:2], held)
        # Cache small tree arrays for single-record traversal and local path explanations.
        self.paths = []
        for estimator in self.forest.estimators_:
            tree = estimator.tree_
            values = tree.value[:, 0, :]
            self.paths.append((tree.children_left.tolist(), tree.children_right.tolist(),
                               tree.feature.tolist(), tree.threshold.tolist(),
                               (values[:, 1] / values.sum(axis=1)).tolist()))
        return self

    def score(self, domain, user_id, extra_data):
        x = np.asarray(features(domain, user_id, extra_data), dtype=np.float32).tolist()
        effects = dict.fromkeys(NAMES, 0.)
        total = 0.
        for left, right, feature, threshold, value in self.paths:
            node = 0
            while left[node] != right[node]:
                idx = feature[node]
                child = left[node] if x[idx] <= threshold[node] else right[node]
                effects[NAMES[idx]] += (value[child] - value[node]) / len(self.paths)
                node = child
            total += value[node]
        raw = total / len(self.paths)
        logit = self.calibrator.intercept_[0] + self.calibrator.coef_[0, 0] * raw
        top = sorted(effects, key=lambda k: abs(effects[k]), reverse=True)[:4]
        return 1 / (1 + math.exp(-logit)), {key: effects[key] for key in top}

    def save(self, path=ARTIFACT):
        joblib.dump(self, path, compress=3)

    @classmethod
    def load(cls, path=ARTIFACT):
        return joblib.load(path)


@lru_cache(maxsize=1)
def baseline():
    return RandomForestFraudScorer.load()


async def adjudicate(domain, user, extra, llm):
    score, effects = baseline().score(domain, user, extra)
    thresholds = RULES["random_forest"]
    low, high = thresholds["auto_pass_threshold"], thresholds["auto_cancel_threshold"]
    if not 0 <= low < high <= 1:
        raise ValueError("Invalid fraud uncertainty band")
    if low < score < high:
        final, reasons = await llm.evaluate_fraud_risk(domain, user, extra)
        return score, effects, "gemini", final, reasons, final >= RULES["llm_scorer"]["cancel_threshold"]
    return score, effects, "random_forest", None, [], score >= high
