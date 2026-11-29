#!/usr/bin/env python3
"""Statistical analysis per research question.

Input: results/summary.csv with one row per run, columns
    run_id, arm, change, dbms, load, rows, contention,
    blocked_session_s, failed_requests, p99_ms, ...
Output: Kruskal-Wallis across arms, then pairwise Mann-Whitney U with Holm
correction and Cliff's delta / Vargha-Delaney A12 effect sizes.

    python analysis/analyze.py results/summary.csv --metric blocked_session_s

Campaign data (experiments/campaign.py collect -> runs.csv), pre-registered tests:
    # H1: arms within each timeout x hold x rate
    python analysis/analyze.py runs.csv --metric total_failed_requests \\
        --by lock_timeout reader_hold_s probe_rate --out h1.csv
    # H2: lock timeouts within each arm x rate, under contention
    python analysis/analyze.py runs.csv --metric total_failed_requests --group lock_timeout \\
        --by arm reader_hold_s probe_rate --where reader_hold_s=15,60 --out h2.csv
Runs that failed, or in which k6 dropped requests, are excluded (pre-registered rule).
"""
from __future__ import annotations

import argparse
import itertools

import numpy as np
import pandas as pd
from scipy import stats


def cliffs_delta(a, b) -> float:
    gt = sum(1 for x in a for y in b if x > y)
    lt = sum(1 for x in a for y in b if x < y)
    return (gt - lt) / (len(a) * len(b))


def a12(a, b) -> float:
    """Vargha-Delaney A12: probability that a value from a exceeds one from b."""
    return (cliffs_delta(a, b) + 1) / 2


def magnitude(d: float) -> str:
    d = abs(d)  # Romano et al. (2006) thresholds
    return "negligible" if d < 0.147 else "small" if d < 0.33 else "medium" if d < 0.474 else "large"


def holm(pvals: list[float]) -> list[float]:
    order = sorted(range(len(pvals)), key=lambda i: pvals[i])
    adj, running = [0.0] * len(pvals), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(pvals) - rank) * pvals[i]))
        adj[i] = running
    return adj


def delta_ci(a, b, n_boot: int, rng) -> tuple[float, float]:
    """95% percentile bootstrap interval for Cliff's delta (resampling within each group)."""
    if n_boot <= 0:
        return float("nan"), float("nan")
    a, b = np.asarray(a, float), np.asarray(b, float)
    ia = rng.integers(0, len(a), size=(n_boot, len(a)))
    ib = rng.integers(0, len(b), size=(n_boot, len(b)))
    ra, rb = a[ia], b[ib]                                   # (n_boot, na), (n_boot, nb)
    d = np.sign(ra[:, :, None] - rb[:, None, :]).mean(axis=(1, 2))
    lo, hi = np.percentile(d, [2.5, 97.5])
    return float(lo), float(hi)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("summary")
    ap.add_argument("--metric", default="blocked_session_s")
    ap.add_argument("--by", nargs="*", default=["change", "dbms"], help="analyse separately per these factors")
    ap.add_argument("--group", default="arm", help="column whose levels are compared (default: arm)")
    ap.add_argument("--where", action="append", default=[], metavar="COL=v1,v2",
                    help="keep only rows with these values, e.g. --where reader_hold_s=15,60")
    ap.add_argument("--bootstrap", type=int, default=10000, help="bootstrap resamples for delta CIs (0 = off)")
    ap.add_argument("--seed", type=int, default=20261129)
    ap.add_argument("--holm", choices=["global", "stratum"], default="global",
                    help="Holm correction across all comparisons in this call (pre-registered) or per stratum")
    ap.add_argument("--out", default=None, help="write every comparison to this CSV")
    args = ap.parse_args()

    df = pd.read_csv(args.summary)
    if "status" in df.columns:
        df = df[df["status"] == "SUCCESS"]
    if "total_dropped_requests" in df.columns:
        dropped = df["total_dropped_requests"].fillna(0) > 0
        if dropped.any():
            print(f"excluded {int(dropped.sum())} runs with dropped requests (pre-registered rule)")
        df = df[~dropped]
    for spec in args.where:
        col, vals = spec.split("=", 1)
        df = df[df[col].astype(str).isin(vals.split(","))]
    rng = np.random.default_rng(args.seed)

    results = []
    for keys, grp in df.groupby(args.by):
        stratum = dict(zip(args.by, keys if isinstance(keys, tuple) else (keys,)))
        print(f"\n=== {stratum} | metric={args.metric}")
        samples = {str(g_): g[args.metric].dropna().tolist() for g_, g in grp.groupby(args.group)}
        samples = {k: v for k, v in samples.items() if len(v) >= 2}
        if len(samples) < 2:
            print("  not enough groups with data")
            continue
        for g_, v in samples.items():
            s_ = pd.Series(v)
            print(f"  {g_:28} n={len(v):3} median={s_.median():10.3f} IQR={s_.quantile(.75) - s_.quantile(.25):10.3f}")
        if len(samples) > 2:
            try:
                h, p_kw = stats.kruskal(*samples.values())
                print(f"  Kruskal-Wallis H={h:.3f} p={p_kw:.4g}")
            except ValueError:
                print("  Kruskal-Wallis: all values identical")
        for a, b in itertools.combinations(samples, 2):
            try:
                p_raw = stats.mannwhitneyu(samples[a], samples[b], alternative="two-sided").pvalue
            except ValueError:
                p_raw = 1.0
            d = cliffs_delta(samples[a], samples[b])
            lo, hi = delta_ci(samples[a], samples[b], args.bootstrap, rng)
            results.append({**stratum, "metric": args.metric, "a": a, "b": b,
                            "n_a": len(samples[a]), "n_b": len(samples[b]),
                            "median_a": float(np.median(samples[a])), "median_b": float(np.median(samples[b])),
                            "p_raw": p_raw, "delta": d, "delta_lo": lo, "delta_hi": hi,
                            "magnitude": magnitude(d), "a12": a12(samples[a], samples[b])})

    if not results:
        return
    if args.holm == "global":
        for r, p_adj in zip(results, holm([r["p_raw"] for r in results])):
            r["p_holm"] = p_adj
    else:
        keyf = lambda r: tuple(r[k] for k in args.by)
        for key in {keyf(r) for r in results}:
            group = [r for r in results if keyf(r) == key]
            for r, p_adj in zip(group, holm([r["p_raw"] for r in group])):
                r["p_holm"] = p_adj
    print(f"\n--- comparisons ({args.holm} Holm over {len(results)})")
    for r in results:
        where = ", ".join(f"{k}={r[k]}" for k in args.by)
        print(f"  [{where}] {r['a']} vs {r['b']}: p_holm={r['p_holm']:.4g} "
              f"delta={r['delta']:+.3f} [{r['delta_lo']:+.3f}, {r['delta_hi']:+.3f}] ({r['magnitude']}) A12={r['a12']:.3f}")
    if args.out:
        pd.DataFrame(results).to_csv(args.out, index=False)
        print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
