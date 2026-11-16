"""
Full experiment runner.
Usage: python evaluation/run_experiment.py
"""
import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


def section(title):
    print("\n" + "=" * 60)
    print("  " + title)
    print("=" * 60)


def main():
    section("STEP 1 -- Regenerating fraud dataset")
    # Run generate_dataset as a subprocess to avoid module-level side effects
    import subprocess
    result = subprocess.run(
        [sys.executable, "generate_dataset.py"],
        capture_output=True, text=True
    )
    print(result.stdout.strip())
    if result.returncode != 0:
        print("WARNING: dataset generation failed:", result.stderr.strip())

    section("STEP 2 -- Fraud Pipeline Evaluation")
    from evaluation.fraud_eval import run_fraud_eval
    run_fraud_eval()

    section("STEP 3 -- Baseline Static Rate Limiter")
    from evaluation.baseline_static_limiter import run_baseline
    run_baseline()

    section("STEP 4 -- Static vs Adaptive Concurrency")
    from evaluation.concurrency_eval import run_concurrency_eval
    static_rows, adaptive_rows = run_concurrency_eval()

    section("EXPERIMENT SUMMARY")
    print("Fraud Pipeline:")
    print("  Pre-filter  : blacklisted users + impossible travel (sync, every request)")
    print("  LLM scorer  : bulk-order patterns (async, flagged bookings only)")
    print()
    if static_rows and adaptive_rows:
        s = static_rows[-1]
        a = adaptive_rows[-1]
        print(f"Rate Limiting at {s['rps']} RPS:")
        print(f"  Static   -- P99: {s['p99']}ms  Queued: {s['queued']}  Rejected: {s['rejected']}")
        print(f"  Adaptive -- P99: {a['p99']}ms  Queued: {a['queued']}  Rejected: {a['rejected']}")
    print()
    print("All evaluations complete.")


if __name__ == "__main__":
    main()
