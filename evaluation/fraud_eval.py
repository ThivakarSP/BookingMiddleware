"""Benchmark the fixed synthetic fixture without opening a platform database."""
import asyncio
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.fraud_scoring.ml_scorer import baseline, adjudicate
from src.fraud_scoring.llm_scorer import scorer_instance
from src.fraud_scoring.pre_filter import evaluate_pre_filter, _velocity


async def benchmark():
    with (ROOT / "evaluation/datasets/labeled_fraud_test_set.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    model = baseline()
    for mode in ("rules", "forest", "hybrid"):
        _velocity.clear()
        tp = tn = fp = fn = calls = flagged = unresolved = 0
        times = []
        for row in rows:
            domain, user = row["domain"], row["user_id"]
            extra = dict(json.loads(row["extra_data_json"]), resource_id=row["resource_id"])
            start = perf_counter_ns()
            decision = evaluate_pre_filter(user, extra, now=datetime(2026,1,1,12,tzinfo=timezone.utc))
            flagged += decision == "flag"
            pred = decision == "block"
            if mode == "forest":
                pred = model.score(domain, user, extra)[0] >= .5
            if mode == "hybrid" and decision == "flag":
                try:
                    _, _, stage, _, _, pred = await adjudicate(domain,user,extra,scorer_instance)
                    calls += stage == "gemini"
                except Exception:
                    calls += 1
                    unresolved += 1
                    continue
            times.append((perf_counter_ns()-start)/1e6)
            actual = int(row["is_fraud"])
            tp += bool(pred and actual)
            fp += bool(pred and not actual)
            tn += bool(not pred and not actual)
            fn += bool(not pred and actual)
        print(mode, dict(tp=tp,fp=fp,tn=tn,fn=fn, precision=tp/max(tp+fp,1),
              recall=tp/max(tp+fn,1), f1=2*tp/max(2*tp+fp+fn,1), fpr=fp/max(fp+tn,1),
              mean_ms=sum(times)/len(times), calls=calls, unresolved=unresolved,
              reduction_pct=100*(1-calls/flagged) if mode=="hybrid" and flagged else None))


def run_fraud_eval():
    asyncio.run(benchmark())


if __name__ == "__main__":
    run_fraud_eval()
