"""
Fraud pipeline evaluation.
Measures precision/recall/F1 for Stage 1 (pre-filter) and full pipeline (pre-filter + LLM).
LLM scorer is replaced with a deterministic mock for reproducibility.
"""
import sys
import os
import time
import csv
import json
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from typing import Tuple, List

class MockFraudScorer:
    async def evaluate_fraud_risk(self, domain: str, user_id: str, extra_data: dict) -> Tuple[float, List[str]]:
        if extra_data.get("bulk_order") is True:
            return 0.92, ["bulk order pattern detected"]
        if extra_data.get("quantity", 1) > 5:
            return 0.85, ["high quantity order"]
        return 0.05, ["no risk signals"]

import src.fraud_scoring.llm_scorer as llm_scorer
llm_scorer.scorer_instance = MockFraudScorer()

from fastapi.testclient import TestClient
from src.gateway.api import app, SessionLocal, engine
from src.data.models import FraudScore, Booking, Base
from evaluation.metrics import precision_recall_f1, print_table


def run_fraud_eval():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    dataset_path = "evaluation/datasets/labeled_fraud_test_set.csv"
    if not os.path.exists(dataset_path):
        print("Dataset not found -- run: python generate_dataset.py")
        return

    results = []

    with TestClient(app) as client:
        with open(dataset_path, "r") as f:
            for row in csv.DictReader(f):
                extra = json.loads(row["extra_data_json"])
                resp = client.post(
                    "/bookings",
                    json={"domain": row["domain"], "resource_id": row["resource_id"], "extra_data": extra},
                    headers={"X-User-Id": row["user_id"]},
                )
                results.append({
                    "row": row,
                    "pre_blocked": resp.status_code == 403,
                    "llm_blocked": False,
                })

        print("Waiting for async LLM scorer to drain queue...")
        time.sleep(3)

        db = SessionLocal()
        try:
            for res in results:
                if res["pre_blocked"]:
                    continue
                row = res["row"]
                bookings = db.query(Booking).filter_by(
                    user_id=row["user_id"], resource_id=row["resource_id"]
                ).all()
                if bookings:
                    fs = db.query(FraudScore).filter_by(booking_id=bookings[-1].id).first()
                    if fs and fs.llm_score is not None and fs.llm_score >= 0.8:
                        res["llm_blocked"] = True
        finally:
            db.close()

    pre_tp = pre_fp = pre_fn = pre_tn = 0
    full_tp = full_fp = full_fn = full_tn = 0

    for res in results:
        is_fraud     = int(res["row"]["is_fraud"])
        pre_blocked  = res["pre_blocked"]
        full_blocked = pre_blocked or res["llm_blocked"]

        if is_fraud:
            pre_tp  += int(pre_blocked);  pre_fn  += int(not pre_blocked)
            full_tp += int(full_blocked); full_fn += int(not full_blocked)
        else:
            pre_fp  += int(pre_blocked);  pre_tn  += int(not pre_blocked)
            full_fp += int(full_blocked); full_tn += int(not full_blocked)

    pre_p,  pre_r,  pre_f1  = precision_recall_f1(pre_tp,  pre_fp,  pre_fn)
    full_p, full_r, full_f1 = precision_recall_f1(full_tp, full_fp, full_fn)

    total       = len(results)
    fraud_total = pre_tp + pre_fn
    clean_total = pre_tn + pre_fp

    print("\n" + "=" * 55)
    print(f"  FRAUD PIPELINE EVALUATION  ({total} samples)")
    print(f"  Fraud: {fraud_total}  |  Clean: {clean_total}")
    print("=" * 55)
    print_table(
        ["Stage", "Precision", "Recall", "F1", "TP", "FP", "FN"],
        [
            ["Pre-filter only", pre_p,  pre_r,  pre_f1,  pre_tp,  pre_fp,  pre_fn],
            ["Full pipeline",   full_p, full_r, full_f1, full_tp, full_fp, full_fn],
        ],
    )
    print()


if __name__ == "__main__":
    run_fraud_eval()
