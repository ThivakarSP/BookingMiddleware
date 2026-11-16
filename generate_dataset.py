"""
Generates the labeled fraud test dataset used by evaluation/fraud_eval.py.

Fraud signal mapping (must match pre_filter.py logic):
  rule_violation  -> blacklisted user OR impossible travel  -> pre-filter BLOCK
  llm_violation   -> bulk_order:true OR high quantity       -> pre-filter FLAG -> LLM scores
  clean           -> normal travel ratio                    -> pre-filter PASS
"""
import csv
import json
import os

data = [
    # 20 clean requests — normal travel ratio, unique users
    *[
        {
            "request_id": f"req_c_{i}",
            "domain": "seat_booking",
            "user_id": f"normal_user_{i}",
            "resource_id": f"L-{100+i}",
            "extra_data_json": json.dumps({"travel_time_mins": 30, "distance_km": 10}),
            "fraud_type": "clean",
            "is_fraud": 0,
        }
        for i in range(20)
    ],
    # 10 rule violations — 5 blacklisted users + 5 impossible travel
    *[
        {
            "request_id": f"req_r_{i}",
            "domain": "seat_booking",
            "user_id": "scammer_99" if i < 5 else f"normal_user_{i+100}",
            "resource_id": f"L-{200+i}",
            "extra_data_json": json.dumps({"travel_time_mins": 1, "distance_km": 500}) if i >= 5 else json.dumps({}),
            "fraud_type": "rule_violation",
            "is_fraud": 1,
        }
        for i in range(10)
    ],
    # 10 LLM violations — bulk_order flag triggers async LLM scoring
    *[
        {
            "request_id": f"req_l_{i}",
            "domain": "seat_booking",
            "user_id": f"normal_user_{i+200}",
            "resource_id": f"L-{300+i}",
            "extra_data_json": json.dumps({"bulk_order": True}),
            "fraud_type": "llm_violation",
            "is_fraud": 1,
        }
        for i in range(10)
    ],
]

os.makedirs("evaluation/datasets", exist_ok=True)
out_path = "evaluation/datasets/labeled_fraud_test_set.csv"
with open(out_path, "w", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=data[0].keys())
    writer.writeheader()
    writer.writerows(data)

print(f"Dataset generated: {len(data)} rows -> {out_path}")
print(f"  clean={sum(1 for r in data if r['is_fraud']==0)}")
print(f"  rule_violation={sum(1 for r in data if r['fraud_type']=='rule_violation')}")
print(f"  llm_violation={sum(1 for r in data if r['fraud_type']=='llm_violation')}")
