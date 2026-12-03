#!/usr/bin/env python3
"""Figure 3: failed requests per run, by condition, one dot per run.

    python analysis/figure_failed_requests.py runs.csv paper/figures/fig3_failed_requests.png

Two panels (20 and 100 requests/s). Within each, nine conditions (reader hold x
lock timeout); the two arms side by side. Symmetric-log y axis, so runs with 0
failures and runs with thousands are both visible.
"""
from __future__ import annotations

import csv
import random
import sys
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ARMS = [("expand-contract", "Expand/contract", "#0072B2", "o"), ("naive", "Naive (one release)", "#D55E00", "s")]
HOLDS = [("0", "no reader"), ("15", "15 s reader"), ("60", "60 s reader")]
TIMEOUTS = [("0", "none"), ("500ms", "500 ms"), ("2s", "2 s")]


def main(src: str, out: str) -> None:
    cell = defaultdict(list)
    for r in csv.DictReader(open(src, encoding="utf-8-sig")):
        if r["status"] != "SUCCESS" or float(r.get("total_dropped_requests") or 0) > 0:
            continue
        cell[(r["arm"], r["lock_timeout"], r["reader_hold_s"], r["probe_rate"])].append(float(r["total_failed_requests"]))

    rng = random.Random(20261203)
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.6), sharey=True)
    for ax, rate in zip(axes, ("20", "100")):
        x0, ticks, labels = 0, [], []
        for gi, (hold, hold_label) in enumerate(HOLDS):
            for lt, lt_label in TIMEOUTS:
                for ai, (arm, _, colour, marker) in enumerate(ARMS):
                    xs = x0 + (ai - 0.5) * 0.36
                    vals = cell[(arm, lt, hold, rate)]
                    ax.scatter([xs + rng.uniform(-0.09, 0.09) for _ in vals], vals, s=9, color=colour,
                               marker=marker, alpha=0.55, linewidths=0)
                    if vals:
                        med = sorted(vals)[len(vals) // 2]
                        ax.plot([xs - 0.14, xs + 0.14], [med, med], color=colour, lw=1.6)
                ticks.append(x0)
                labels.append(lt_label)
                x0 += 1
            if gi < len(HOLDS) - 1:
                ax.axvline(x0 - 0.5, color="#bbbbbb", lw=0.8)
        for gi, (_, hold_label) in enumerate(HOLDS):
            ax.text(gi * 3 + 1, -0.17, hold_label, ha="center", va="top", transform=ax.get_xaxis_transform(), fontsize=9)
        ax.set_xticks(ticks)
        ax.set_xticklabels(labels, fontsize=8)
        ax.set_xlim(-0.6, x0 - 0.4)
        ax.set_yscale("symlog", linthresh=1)
        ax.set_ylim(-0.3, 20000)
        ax.set_title(f"{rate} requests per second", fontsize=10)
        ax.grid(axis="y", color="#e6e6e6", lw=0.6)
        ax.set_axisbelow(True)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
    axes[0].set_ylabel("Failed requests per release (symlog)")
    handles = [plt.Line2D([], [], color=c, marker=m, ls="", label=l) for _, l, c, m in ARMS]
    fig.legend(handles=handles, loc="upper center", ncol=2, frameon=False, fontsize=9)
    fig.text(0.5, 0.005, "Lock timeout within each contention level; bar = median of 30 runs", ha="center", fontsize=8, color="#555555")
    fig.tight_layout(rect=(0, 0.05, 1, 0.93))
    fig.savefig(out, dpi=200)
    print(f"wrote {out}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
