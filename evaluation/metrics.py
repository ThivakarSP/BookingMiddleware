"""
Shared metrics utilities for evaluation scripts.
"""
from typing import List, Tuple


def precision_recall_f1(tp: int, fp: int, fn: int) -> Tuple[float, float, float]:
    p = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    r = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * p * r / (p + r) if (p + r) > 0 else 0.0
    return round(p, 4), round(r, 4), round(f1, 4)


def p99_latency(latencies_ms: List[float]) -> float:
    if not latencies_ms:
        return 0.0
    s = sorted(latencies_ms)
    idx = max(0, int(len(s) * 0.99) - 1)
    return round(s[idx], 2)


def p50_latency(latencies_ms: List[float]) -> float:
    if not latencies_ms:
        return 0.0
    s = sorted(latencies_ms)
    idx = len(s) // 2
    return round(s[idx], 2)


def throughput(total_requests: int, duration_secs: float) -> float:
    if duration_secs <= 0:
        return 0.0
    return round(total_requests / duration_secs, 2)


def print_table(headers: List[str], rows: List[List]) -> None:
    col_widths = [max(len(str(h)), max((len(str(r[i])) for r in rows), default=0))
                  for i, h in enumerate(headers)]
    fmt = "  ".join(f"{{:<{w}}}" for w in col_widths)
    sep = "  ".join("-" * w for w in col_widths)
    print(fmt.format(*headers))
    print(sep)
    for row in rows:
        print(fmt.format(*row))
