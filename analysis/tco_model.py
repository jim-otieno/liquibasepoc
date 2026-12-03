#!/usr/bin/env python3
"""Three-year total cost of ownership: expand/contract vs GoldenGate vs Debezium.

An analytical model with every assumption stated, for routine, release-driven
breaking schema changes (renames, type changes, splits) on one production
database. Prices are list prices; engineering hours are assumptions, so the
model reports, besides point estimates, the BREAK-EVEN effort: how many extra
engineering hours per change expand/contract could cost before it stops being
the cheapest option. That figure does not depend on guessing its own effort.

    python analysis/tco_model.py paper/analysis/tco [--figure paper/figures/fig5_tco.png]

Writes <out>_scenarios.csv, <out>_sensitivity.csv and prints a summary.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass, replace
from pathlib import Path

YEARS = 3
HOURS_PER_YEAR = 8760

# --- prices (USD) -----------------------------------------------------------
GG_LICENCE_PER_PROCESSOR = 17_500      # Oracle Technology Global Price List, 2026: GoldenGate, Processor
GG_SUPPORT_PER_PROCESSOR = 3_850       # same list: Software Update License & Support, per year (22%)
MSK_BROKER_HOUR = 0.21                 # AWS MSK pricing, kafka.m5.large, us-east-1
MSK_STORAGE_GB_MONTH = 0.10            # AWS MSK pricing, standard storage, us-east-1
RDS_TARGET_HOUR = 116 / 730            # RDS for PostgreSQL db.m6g.large, us-east-1, on-demand (Bytebase, from AWS)
EC2_WORKER_HOUR = 0.096                # EC2 m6i.large on-demand, us-east-1 [approximate; verify]


@dataclass(frozen=True)
class Assumptions:
    changes_per_year: float = 24         # breaking schema changes a year
    rate: float = 100                    # engineering cost, USD per hour
    db_vcpus: int = 8                    # vCPUs of the production database host (and of the target)
    gg_already_licensed: bool = False    # GoldenGate licences and support already paid for other uses
    migration_days: float = 3            # days a replication target runs per migration
    # expand/contract (Liquibase OSS + phase linter + pipeline)
    ec_setup_h: float = 80               # one-off: pipeline, linter, conventions, training
    ec_change_h: float = 8               # extra per breaking change vs a one-release change
    # GoldenGate blue-green per migration
    gg_setup_h: float = 120              # one-off: install, configure, training
    gg_ops_h_month: float = 4            # running the replication estate
    gg_change_h: float = 24              # per migration: mapping, initial load, validation, cutover
    # Debezium (Kafka on MSK) blue-green per migration
    dbz_setup_h: float = 200             # one-off: Kafka, Connect, sink/transform, monitoring
    dbz_ops_h_month: float = 8           # running Kafka and Connect
    dbz_change_h: float = 28             # per migration
    msk_brokers: int = 3
    msk_storage_gb: float = 100          # per broker


def processors(a: Assumptions) -> float:
    """Oracle on AWS: 2 vCPUs = 1 processor licence (hyper-threading on); source + target."""
    return 2 * a.db_vcpus / 2


def costs(a: Assumptions) -> dict[str, dict[str, float]]:
    n = a.changes_per_year * YEARS
    target_infra = a.migration_days * 24 * RDS_TARGET_HOUR          # per migration
    ec = {
        "licence": 0.0,
        "infrastructure": 0.0,
        "setup": a.ec_setup_h * a.rate,
        "operations": 0.0,
        "per_change": n * a.ec_change_h * a.rate,
    }
    gg = {
        "licence": 0.0 if a.gg_already_licensed else
                   processors(a) * (GG_LICENCE_PER_PROCESSOR + YEARS * GG_SUPPORT_PER_PROCESSOR),
        "infrastructure": n * target_infra,
        "setup": a.gg_setup_h * a.rate,
        "operations": a.gg_ops_h_month * 12 * YEARS * a.rate,
        "per_change": n * a.gg_change_h * a.rate,
    }
    dbz = {
        "licence": 0.0,
        "infrastructure": (a.msk_brokers * MSK_BROKER_HOUR * HOURS_PER_YEAR * YEARS
                           + a.msk_brokers * a.msk_storage_gb * MSK_STORAGE_GB_MONTH * 12 * YEARS
                           + EC2_WORKER_HOUR * HOURS_PER_YEAR * YEARS          # one Kafka Connect worker
                           + n * target_infra),
        "setup": a.dbz_setup_h * a.rate,
        "operations": a.dbz_ops_h_month * 12 * YEARS * a.rate,
        "per_change": n * a.dbz_change_h * a.rate,
    }
    out = {"expand/contract": ec, "GoldenGate": gg, "Debezium": dbz}
    for v in out.values():
        v["total"] = sum(v.values())
    return out


def break_even_hours(a: Assumptions) -> dict[str, float]:
    """Extra engineering hours per change at which expand/contract costs as much as each rival."""
    c = costs(a)
    n = a.changes_per_year * YEARS
    base = c["expand/contract"]["setup"]
    return {k: (c[k]["total"] - base) / (n * a.rate) for k in ("GoldenGate", "Debezium")}


SENSITIVITY = {   # parameter: (low, high)
    "changes_per_year": (6, 60),
    "rate": (60, 150),
    "db_vcpus": (4, 16),
    "migration_days": (1, 7),
    "ec_change_h": (4, 16),
    "ec_setup_h": (40, 160),
    "gg_change_h": (16, 40),
    "dbz_change_h": (20, 48),
    "gg_ops_h_month": (2, 8),
    "dbz_ops_h_month": (4, 16),
    "gg_already_licensed": (False, True),
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path, help="output prefix, e.g. paper/analysis/tco")
    ap.add_argument("--figure", type=Path, default=None)
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    base = Assumptions()

    c = costs(base)
    print(f"3-year TCO, base case ({base.changes_per_year:.0f} breaking changes a year, USD {base.rate:.0f}/h, "
          f"{base.db_vcpus}-vCPU database -> {processors(base):.0f} GoldenGate processor licences)")
    print(f"{'':<17}{'licence':>10}{'infra':>10}{'setup':>9}{'ops':>9}{'changes':>10}{'TOTAL':>11}")
    for k, v in c.items():
        print(f"{k:<17}{v['licence']:>10,.0f}{v['infrastructure']:>10,.0f}{v['setup']:>9,.0f}"
              f"{v['operations']:>9,.0f}{v['per_change']:>10,.0f}{v['total']:>11,.0f}")
    be = break_even_hours(base)
    print(f"break-even extra effort for expand/contract: {be['GoldenGate']:.0f} h/change vs GoldenGate, "
          f"{be['Debezium']:.0f} h/change vs Debezium (assumed: {base.ec_change_h:.0f} h)")

    with open(f"{args.out}_scenarios.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["changes_per_year", "approach", "licence", "infrastructure", "setup", "operations",
                    "per_change", "total", "break_even_h_vs_this"])
        for n in (6, 12, 24, 36, 48, 60):
            a = replace(base, changes_per_year=n)
            cc, bb = costs(a), break_even_hours(a)
            for k, v in cc.items():
                w.writerow([n, k] + [round(v[x]) for x in ("licence", "infrastructure", "setup", "operations",
                                                            "per_change", "total")] + [round(bb.get(k, 0), 1)])

    rows = []
    for p, (lo, hi) in SENSITIVITY.items():
        for level, val in (("low", lo), ("high", hi)):
            a = replace(base, **{p: val})
            cc, bb = costs(a), break_even_hours(a)
            rows.append({"parameter": p, "level": level, "value": val,
                         "ec_total": round(cc["expand/contract"]["total"]),
                         "gg_total": round(cc["GoldenGate"]["total"]),
                         "dbz_total": round(cc["Debezium"]["total"]),
                         "ec_cheapest": cc["expand/contract"]["total"] < min(cc["GoldenGate"]["total"], cc["Debezium"]["total"]),
                         "break_even_vs_gg_h": round(bb["GoldenGate"], 1),
                         "break_even_vs_dbz_h": round(bb["Debezium"], 1)})
    with open(f"{args.out}_sensitivity.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print("\nsensitivity (one parameter at a time):")
    for r in rows:
        print(f"  {r['parameter']:<17}{r['level']:<5}{r['value']:>6}  EC {r['ec_total']:>9,}  GG {r['gg_total']:>9,}  "
              f"DBZ {r['dbz_total']:>9,}  EC cheapest: {str(r['ec_cheapest']):<5}  break-even {r['break_even_vs_gg_h']:>5} / {r['break_even_vs_dbz_h']:>5} h")
    worst = min(min(r["break_even_vs_gg_h"], r["break_even_vs_dbz_h"]) for r in rows)
    print(f"lowest break-even across the sensitivity range: {worst:.0f} extra hours per change")
    with open(f"{args.out}_assumptions.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["assumption", "base", "low", "high"])
        for k, v in asdict(base).items():
            lo, hi = SENSITIVITY.get(k, ("", ""))
            w.writerow([k, v, lo, hi])

    if args.figure:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        ns = list(range(4, 61, 2))
        fig, ax = plt.subplots(figsize=(7.5, 4.2))
        style = {"expand/contract": ("#0072B2", "-"), "GoldenGate": ("#D55E00", "-"), "Debezium": ("#7a5195", "--")}
        for k, (col, ls) in style.items():
            ys = [costs(replace(base, changes_per_year=n))[k]["total"] / 1000 for n in ns]
            ax.plot(ns, ys, color=col, ls=ls, lw=2, label=k)
            ax.text(ns[-1] + 0.8, ys[-1], f"{k}\n{ys[-1]:,.0f}k", color=col, fontsize=8, va="center")
        ax.axvline(base.changes_per_year, color="#9aa5b1", lw=0.8, ls=":")
        ax.text(base.changes_per_year + 0.5, ax.get_ylim()[1] * 0.97, "base case", fontsize=7.5, color="#5f6b7a", va="top")
        ax.set_xlabel("Breaking schema changes per year")
        ax.set_ylabel("3-year total cost (USD thousands)")
        ax.set_xlim(4, 70)
        ax.set_ylim(0, None)
        ax.grid(axis="y", color="#e6e6e6", lw=0.6)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        fig.text(0.01, 0.01, "List prices; engineering effort as assumed in Section 6.3; USD 100/h; 8-vCPU database.",
                 fontsize=7, color="#5f6b7a")
        fig.tight_layout(rect=(0, 0.04, 1, 1))
        fig.savefig(args.figure, dpi=200)
        print("wrote", args.figure)


if __name__ == "__main__":
    main()
