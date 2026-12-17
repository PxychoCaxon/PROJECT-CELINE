"""Deterministic workload planning in USD. Simulations are illustrative, not provider benchmarks."""

import argparse
import json
import math
import random
from decimal import Decimal
from pathlib import Path
from statistics import mean


BUDGETS = ("interaction", "optional", "background", "reflection", "autonomous")
LIMITS = [1200, 160, 80, 60, 32]
# Average usage assumptions per metered attempt. Dialogue input uses the range
# of representative o200k_base fixture medians, with allowance for framing.
UNITS = [(4100, 180), (3200, 250), (4000, 350), (5800, 500), (3500, 330)]
DRAW_EXTRA = (13000, 1600)
PRICES = {
    "google": (Decimal(".25"), Decimal("1.50")),
    "openai": (Decimal(".75"), Decimal("4.50")),
    "anthropic": (Decimal("1"), Decimal("5")),
    "openrouter": (Decimal(".75"), Decimal("4.50")),
}
# Opportunities per day: turns, optional operations, media sessions,
# independently eligible reflection chunks, independent appraisals, drawings.
WORKLOADS = {
    "absent": (0, 0, 1, 2, 2, 0),
    "light": (4, 2, 1, 3, 3, 0),
    "moderate": (14, 7, 2, 4, 5, 0),
    "heavy": (60, 30, 3, 6, 8, 0),
    "research": (7, 6, 8, 8, 12, 0),
    "multimodal": (20, 26, 3, 6, 8, 6),
    "autonomy": (8, 4, 3, 8, 18, 0),
}
# Headroom multipliers are product choices for burst tolerance relative to
# each workload's simulated p99. A common 1.75 covers moderate demand. Larger
# background factors allow multi-day research catch-up; smaller interaction
# headroom for the high-traffic profile protects against unusual request bursts.
PLANS = {
    "cloud-economy": ("light", (2, 2, 3, 2.75, 2.5),
                      {"rss_sessions": 1, "youtube_sessions": 0, "web_sessions": 0}),
    "balanced": ("moderate", (1.75, 2, 2.25, 3, 3.25), {}),
    "local-inference": ("moderate", (1.75, 2, 2.25, 3, 3.25), {}),
    "high-autonomy": ("autonomy", (1.9, 3, 2.6, 2.5, 2.8),
                      {"max_active_goals": 7, "daily_new_goals": 3}),
    "research-intensive": ("research", (2, 2.2, 2.1, 2.7, 2.9),
                           {"rss_sessions": 4, "youtube_sessions": 2,
                            "web_sessions": 2, "research_depth": 4}),
    "interaction-intensive": ("heavy", (1.45, 2.1, 1.75, 2.75, 3.1), {}),
    "full-multimodal": ("multimodal", (1.55, 2.25, 2.2, 2.5, 2.9),
                       {"visual_enabled": True, "visual_daily_model_calls": 20, "visual_daily_renders": 24}),
}


def daily(rng, workload):
    turns, optional, media, reflection, autonomous, drawings = workload
    # Correlate demand on busy days. Model each stage and retry as a separate attempt.
    day_factor = rng.uniform(0.7, 1.3)

    def count(n):
        return round(n * day_factor)

    t, o, m, r, a, v = map(count, (turns, optional, media, reflection, autonomous, drawings))
    interaction = sum(3 + (rng.random() < 0.12) + (rng.random() < 0.04) for _ in range(t))
    optional = sum(1 + (rng.random() < 0.23) for _ in range(o))
    background = sum((3 + rng.randint(0, 2)) if rng.random() < 0.85 else 0 for _ in range(m))
    reflection = sum(1 + (rng.random() < 0.12) for _ in range(r) if rng.random() < 0.81)
    autonomous = sum(1 + (rng.random() < 0.18) for _ in range(a) if rng.random() < 0.78)
    return (interaction + v * 2, optional, background, reflection, autonomous), v * 2


def percentile(rows, q):
    return sorted(rows)[math.ceil(len(rows)*q)-1]


def samples(workload, limits, visual_limit=12):
    days = []
    for seed in (17, 83, 101, 211):
        rng = random.Random(seed)
        for _ in range(360):
            offered, raw_drawings = daily(rng, workload)
            regular = offered[0] - raw_drawings
            drawings = min(visual_limit, raw_drawings, max(0, limits[0] - regular))
            admitted = (min(regular, limits[0]) + drawings,
                        *[min(n, cap) for n, cap in zip(offered[1:], limits[1:])])
            usage = [sum(n * pair[i] for n, pair in zip(admitted, UNITS)) + drawings * DRAW_EXTRA[i]
                     for i in range(2)]
            days.append((offered, admitted, usage))
    return days


def metrics(rows):
    i, o = (round(30 * mean(d[2][j] for d in rows)) for j in range(2))
    return {
        "attempts_per_day": round(mean(sum(d[1]) for d in rows), 2),
        "monthly_input": i, "monthly_output": o,
        "usd": {provider: str(((i * p + o * q) / 1_000_000).quantize(Decimal(".01")))
                for provider, (p, q) in PRICES.items()},
        "offered_p99": [percentile([d[0][j] for d in rows], .99) for j in range(5)],
        "denied_fraction": round(1 - sum(sum(d[1]) for d in rows)/max(1, sum(sum(d[0]) for d in rows)), 5),
    }


def profiles():
    result = {}
    for name, (workload, factors, overrides) in PLANS.items():
        offered = metrics(samples(WORKLOADS[workload], LIMITS))["offered_p99"]
        caps = {f"daily_{k}_calls": math.ceil(Decimal(n) * Decimal(str(factor)))
                for k, n, factor in zip(BUDGETS, offered, factors)}
        result[name] = {"cognition": {**caps, **overrides}, "world": {}}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--presets", type=Path, help="write the reproducible preset overrides")
    args = parser.parse_args()
    presets = profiles()
    if args.presets:
        args.presets.write_text(json.dumps(presets, indent=2) + "\n", encoding="utf8")
    cases = {name: metrics(samples(workload, LIMITS)) for name, workload in WORKLOADS.items()}
    maximal = [n * 30 for n in LIMITS]
    cases["maximum-permitted"] = metrics([
        (LIMITS, LIMITS, [sum(n * pair[i] for n, pair in zip(LIMITS, UNITS)) + 12 * DRAW_EXTRA[i]
                         for i in range(2)])
    ])
    assert sum(maximal) == 45960
    forecast = {
        name: metrics(samples(WORKLOADS[workload],
                              [presets[name]["cognition"][f"daily_{k}_calls"] for k in BUDGETS],
                              overrides.get("visual_daily_model_calls", 12)))
        for name, (workload, _, overrides) in PLANS.items()
    }
    print(json.dumps({"cases": cases, "profiles": forecast}, indent=2))


if __name__ == "__main__":
    main()
