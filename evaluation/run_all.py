import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from evaluation.fraud_eval import run_fraud_eval
from evaluation.baseline_static_limiter import run_baseline
from evaluation.concurrency_eval import run_concurrency_eval

if __name__ == "__main__":
    print("=" * 60)
    print("  FRAUD EVALUATION")
    print("=" * 60)
    run_fraud_eval()

    print("=" * 60)
    print("  BASELINE STATIC LIMITER")
    print("=" * 60)
    run_baseline()

    print("=" * 60)
    print("  CONCURRENCY EVALUATION")
    print("=" * 60)
    run_concurrency_eval()
