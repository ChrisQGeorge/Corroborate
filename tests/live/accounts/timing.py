"""Statistic for response-time comparison between existing and unknown identifiers.

Three arms: existing accounts, unknown identifiers and a second set of existing accounts (control). The noise floor is
the 95th percentile of |median(existing) - median(control)| over bootstrap resamples. A run whose tolerance exceeds a
quarter of the existing-arm median cannot tell anything and is reported as inconclusive, never as a pass.
"""
import json
import os
import random
import statistics

ARMS = ("existing", "unknown", "control")
SAMPLES, WARMUP, RESAMPLES = 200, 20, 1000


def schedule(seed: int) -> list:
    """Randomly interleaved arm order: WARMUP requests that are dropped, then SAMPLES per arm."""
    rng = random.Random(seed)
    order = [a for a in ARMS for _ in range(SAMPLES)]
    rng.shuffle(order)
    return [(rng.choice(ARMS), False) for _ in range(WARMUP)] + [(a, True) for a in order]


def median_gap(a: list, b: list) -> float:
    return abs(statistics.median(a) - statistics.median(b))


def judge(name: str, seed: int, times: dict, floor_ms: float = 10.0) -> dict:
    rng = random.Random(seed + 1)
    draws = sorted(median_gap(rng.choices(times["existing"], k=SAMPLES), rng.choices(times["control"], k=SAMPLES))
                   for _ in range(RESAMPLES))
    noise = draws[int(0.95 * RESAMPLES) - 1]
    tolerance = max(3 * noise, floor_ms)
    existing = statistics.median(times["existing"])
    gap = median_gap(times["existing"], times["unknown"])
    report = {"test": name, "seed": seed, "n": {a: len(times[a]) for a in ARMS},
              "median_ms": {a: round(statistics.median(times[a]), 2) for a in ARMS},
              "p90_ms": {a: round(statistics.quantiles(times[a], n=10)[8], 2) for a in ARMS},
              "gap_ms": round(gap, 2), "noise_ms": round(noise, 2), "tolerance_ms": round(tolerance, 2)}
    report["verdict"] = ("inconclusive" if tolerance > 0.25 * existing else "pass" if gap <= tolerance else "fail")
    line = json.dumps(report)
    print("TIMING " + line)
    if os.environ.get("TIMING_OUT"):
        with open(os.environ["TIMING_OUT"], "a") as out:
            out.write(line + "\n")
    return report
