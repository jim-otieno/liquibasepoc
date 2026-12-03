#!/usr/bin/env python3
"""Figure 4: what users meet while the expand DDL competes with a long reader.

    python analysis/figure_lock_timeline.py OUT.png RUN_DIR [RUN_DIR ...]

One panel per run (give runs that differ only in lock timeout). Time is
seconds since the DDL first queued behind the reader (long_reader.txt).
Per 100 ms lock sample: application queries waiting for a lock (area), and
whether the DDL itself was waiting (band). Below each, requests that failed
in each second (k6.csv.gz). Shaded: the 15 s the reader holds its lock.
"""
from __future__ import annotations

import csv
import gzip
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

BLUE, ORANGE, RED, GREY = "#0072B2", "#D55E00", "#b2182b", "#9aa5b1"
LABEL = {"0": "No lock timeout", "2s": "lock_timeout = 2 s", "500ms": "lock_timeout = 500 ms"}


def ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def kv(path: Path) -> dict:
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)


def load(run: Path):
    params, reader = kv(run / "run-params.txt"), kv(run / "long_reader.txt")
    t0 = ts(reader["first_blocked_utc"])
    t_rel = ts(reader["released_utc"]) - t0
    app, ddl = Counter(), set()
    with (run / "locks.csv").open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            t = round(ts(r["ts_utc"]) - t0, 1)
            if r["lock_mode"] == "AccessExclusiveLock":
                ddl.add(t)
            else:
                app[t] += 1
    # Failed requests per k6 second (k6 timestamps are whole seconds), as seconds since t0.
    fails = Counter()
    with gzip.open(run / "k6.csv.gz", "rt", newline="") as fh:
        for r in csv.DictReader(fh):
            if r.get("metric_name") == "zdm_available" and float(r["metric_value"]) < 1:
                fails[float(r["timestamp"]) - t0] += 1
    return params, t_rel, app, ddl, fails


def main(out: str, runs: list[str]) -> None:
    data = [load(Path(r)) for r in runs]
    lo, hi = -3.0, 22.0
    grid = [round(lo + i * 0.1, 1) for i in range(int((hi - lo) * 10) + 1)]
    ymax = max(max(a.values(), default=0) for _, _, a, _, _ in data) * 1.15
    fmax = max(max(f.values(), default=0) for *_, f in data)
    fig, axes = plt.subplots(len(data), 1, figsize=(9.5, 2.25 * len(data) + 0.6), sharex=True)
    for ax, (params, t_rel, app, ddl, fails) in zip(axes, data):
        ax.axvspan(0, t_rel, color="#eef1f4", zorder=0)
        ys = [app.get(t, 0) for t in grid]
        ax.fill_between(grid, ys, step="mid", color=BLUE, alpha=0.35, lw=0, zorder=2)
        ax.step(grid, ys, where="mid", color=BLUE, lw=0.9, zorder=3)
        for t in grid:
            if t in ddl:
                ax.add_patch(plt.Rectangle((t - 0.05, ymax * 0.93), 0.1, ymax * 0.07, color=ORANGE, lw=0, zorder=4))
        # Failed requests on their own right-hand axis (same scale in every panel).
        fx = ax.twinx()
        secs = sorted(s for s in fails if lo <= s <= hi)
        if secs:
            fx.bar(secs, [fails[s] for s in secs], width=0.9, color=RED, alpha=0.75, zorder=5, align="edge")
        fx.set_ylim(0, max(fmax, 1) * 2.6)   # bars use the lower part of the panel
        fx.set_ylabel("failed / s", fontsize=8, color=RED)
        fx.tick_params(labelsize=7.5, colors=RED)
        fx.spines["top"].set_visible(False)
        total_failed = sum(n for s, n in fails.items() if lo <= s <= hi)
        ax.set_ylim(0, ymax)
        ax.set_ylabel("queries waiting", fontsize=8)
        ax.tick_params(labelsize=8)
        ax.spines["top"].set_visible(False)
        ax.set_title(LABEL.get(params["lock_timeout"], params["lock_timeout"]), loc="left", fontsize=9.5,
                     weight="bold", pad=4)
        ax.set_title(f"{total_failed} failed requests in this window", loc="right", fontsize=8.5, pad=4,
                     color=RED if total_failed else "#4a5560")
    axes[-1].set_xlabel("Seconds since the DDL first queued behind the reader (shaded: reader holds its lock for 15 s)",
                        fontsize=8.5)
    axes[-1].set_xlim(lo, hi)
    handles = [plt.Rectangle((0, 0), 1, 1, color=BLUE, alpha=0.5, label="application queries waiting for a lock"),
               plt.Rectangle((0, 0), 1, 1, color=ORANGE, label="DDL waiting for its lock"),
               plt.Rectangle((0, 0), 1, 1, color=RED, alpha=0.8, label="failed requests per second (right axis)")]
    fig.legend(handles=handles, loc="upper center", ncol=3, frameon=False, fontsize=8.5)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(out, dpi=200)
    print("wrote", out, "| failed in window:",
          [sum(n for s, n in f.items() if lo <= s <= hi) for *_, f in data], "| fmax", fmax, "| ymax", round(ymax, 1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
