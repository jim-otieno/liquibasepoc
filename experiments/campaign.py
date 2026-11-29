#!/usr/bin/env python3
"""Plan and collect an experiment campaign run on Jenkins (pipelines/Jenkinsfile.matrix).

A campaign is a randomised, replicated plan over the factors the RDS pipeline
(pipelines/Jenkinsfile.rds) can vary today:

    arm             migration strategy: expand-contract (the phase model) or naive (A0)
    lock_timeout    PostgreSQL lock_timeout for every DDL ('2s', '500ms', '0' = none)
    reader_hold_s   contention: seconds a long reader holds after the expand DDL
                    queues behind it (0 = no reader)
    probe_rate      k6 requests per second

Each run gets an id (c0001, ...) that is stable for a given plan, so a stopped
campaign can be restarted and skips the runs that already succeeded.

    # write the plan (what Jenkinsfile.matrix does first)
    python experiments/campaign.py plan --arms expand-contract,naive --lock-timeouts 2s,0 --reader-holds 0,15 \\
        --probe-rates 20 --replicates 3 --out plan.csv [--done-dir <campaign dir>]

    # one table of every run, ready for analysis/analyze.py
    python experiments/campaign.py collect <campaign dir> --out runs.csv

collect reads <campaign dir>/<run id>/{run-params.txt,status.txt,summary.csv}
and writes:
    runs.csv     one row per run: settings, status, and the expand-phase and
                 whole-run measures (expand_failed_requests, total_p99_ms, ...).
                 'arm' is the strategy, 'treatment' is arm + lock timeout. Compare
                 arms on the total_* columns (the naive arm has no expand phase;
                 its schema change is the 'release' phase):
                   python analysis/analyze.py runs.csv --metric total_failed_requests \\
                       --by lock_timeout reader_hold_s probe_rate
                 and lock timeouts within each arm with --group lock_timeout
                 --by arm reader_hold_s probe_rate.
    phases.csv   one row per run per phase, with the run's settings.

Only the Python standard library is used, so it runs on the Jenkins host as is.
"""
from __future__ import annotations

import argparse
import csv
import itertools
import random
import sys
from pathlib import Path

PLAN_FIELDS = ["run_id", "cell", "arm", "lock_timeout", "reader_hold_s", "probe_rate", "replicate"]
SETTINGS = ["run_tag", "build", "arm", "commit", "started_utc", "seed_rows", "probe_rate", "reader_hold_s",
            "lock_timeout", "warmup_s", "steady_s", "drain_s", "jenkins_instance_type", "rds_instance_class",
            "pg_version", "max_connections", "k6_max_vus"]
MEASURES = ["seconds", "blocked_session_s", "max_lock_wait_s", "requests", "failed_requests",
            "availability_pct", "p95_ms", "p99_ms", "dropped_requests"]
READER = ["mode", "blocked", "wait_before_block_s", "held_total_s"]


def csv_list(text: str) -> list[str]:
    return [v.strip() for v in text.split(",") if v.strip()]


def build_plan(arms, lock_timeouts, reader_holds, probe_rates, replicates: int, seed: int) -> list[dict]:
    cells = list(itertools.product(arms, lock_timeouts, reader_holds, probe_rates))
    plan = []
    for arm, lt, hold, rate in cells:
        # A single-arm plan keeps the pilot's cell names, so its campaign can still resume.
        cell = (f"{arm}|" if len(arms) > 1 else "") + f"lt={lt}|hold={hold}|rate={rate}"
        for r in range(1, replicates + 1):
            plan.append({"cell": cell, "arm": arm, "lock_timeout": lt, "reader_hold_s": hold,
                         "probe_rate": rate, "replicate": r})
    # Ids follow the sorted design, so they do not depend on the shuffle;
    # the run order is randomised (internal validity: drift, warm caches, time of day).
    for i, run in enumerate(plan, 1):
        run["run_id"] = f"c{i:04d}"
    random.Random(seed).shuffle(plan)
    return plan


def read_kv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def succeeded(run_dir: Path) -> bool:
    return read_kv(run_dir / "status.txt").get("result") == "SUCCESS" and (run_dir / "summary.csv").exists()


def cmd_plan(args) -> None:
    plan = build_plan(csv_list(args.arms), csv_list(args.lock_timeouts), csv_list(args.reader_holds),
                      csv_list(args.probe_rates), args.replicates, args.seed)
    total = len(plan)
    if args.done_dir:
        # A run id only means "already done" if that run had the same settings.
        # Otherwise the campaign directory belongs to a different design (for
        # example the same CAMPAIGN name reused with other ARMS): refuse, rather
        # than silently mixing designs.
        clashes = []
        for r in plan:
            done = read_kv(Path(args.done_dir) / r["run_id"] / "run-params.txt")
            if not done:
                continue
            had = (done.get("arm") or "expand-contract", done.get("lock_timeout"),
                   done.get("reader_hold_s"), done.get("probe_rate"))
            want = (r["arm"], r["lock_timeout"], str(r["reader_hold_s"]), str(r["probe_rate"]))
            if had != want:
                clashes.append(f"  {r['run_id']}: planned {want}, found {had}")
        if clashes:
            sys.exit(f"{args.done_dir} holds runs from a different plan:\n" + "\n".join(clashes[:10]) +
                     "\nUse a new CAMPAIGN name for a new design, or the same parameters to resume.")
        plan = [r for r in plan if not succeeded(Path(args.done_dir) / r["run_id"])]
    with open(args.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=PLAN_FIELDS)
        w.writeheader()
        w.writerows(plan)
    print(f"plan: {total} runs in {total // args.replicates} cells x {args.replicates} replicates; "
          f"{len(plan)} still to run -> {args.out}")


def cmd_collect(args) -> None:
    root = Path(args.campaign_dir)
    run_rows, phase_rows = [], []
    for run_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        params = read_kv(run_dir / "run-params.txt")
        status = read_kv(run_dir / "status.txt")
        reader = read_kv(run_dir / "long_reader.txt")
        base = {k: params.get(k, "") for k in SETTINGS}
        base["run_tag"] = base["run_tag"] or run_dir.name
        base["status"] = status.get("result", "UNKNOWN")
        base["arm"] = base["arm"] or "expand-contract"   # runs before the arm factor existed
        base["treatment"] = f"{base['arm']}|lock_timeout={base['lock_timeout']}"
        for k in READER:
            base[f"reader_{k}"] = reader.get(k, "")
        row = dict(base)
        phases = {}
        summary = run_dir / "summary.csv"
        if summary.exists():
            with summary.open() as fh:
                for p in csv.DictReader(fh):
                    phases[p["phase"]] = p
                    phase_rows.append({**base, "phase": p["phase"], **{m: p.get(m, "") for m in MEASURES}})
        for prefix, phase in (("expand", "expand"), ("release", "release"),
                              ("steady", "steady-v1"), ("total", "total")):
            for m in MEASURES:
                row[f"{prefix}_{m}"] = phases.get(phase, {}).get(m, "")
        run_rows.append(row)

    if not run_rows:
        sys.exit(f"no run directories in {root}")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(run_rows[0].keys()))
        w.writeheader()
        w.writerows(run_rows)
    phases_out = out.with_name("phases.csv")
    if phase_rows:
        with phases_out.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(phase_rows[0].keys()))
            w.writeheader()
            w.writerows(phase_rows)

    ok = [r for r in run_rows if r["status"] == "SUCCESS"]
    print(f"collected {len(run_rows)} runs ({len(ok)} succeeded) -> {out}, {phases_out}")
    # Per-cell overview of the expand phase (medians), for a first look in the build log.
    cells: dict[tuple, list[dict]] = {}
    for r in ok:
        cells.setdefault((r["arm"], r["lock_timeout"], r["reader_hold_s"], r["probe_rate"]), []).append(r)

    def median(rows, key):
        vals = sorted(float(r[key]) for r in rows if r[key] not in ("", None))
        if not vals:
            return ""
        mid = len(vals) // 2
        return round(vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2, 2)

    print(f"\n{'arm':<17}{'lock_timeout':<13}{'hold_s':>7}{'rate':>6}{'n':>4}{'failed':>8}{'avail%':>9}"
          f"{'blocked_s':>11}{'max_wait':>10}{'p99_ms':>9}   (whole run, medians)")
    for (arm, lt, hold, rate), rows in sorted(cells.items()):
        print(f"{arm:<17}{lt:<13}{hold:>7}{rate:>6}{len(rows):>4}{median(rows, 'total_failed_requests'):>8}"
              f"{median(rows, 'total_availability_pct'):>9}"
              f"{median(rows, 'total_blocked_session_s'):>11}{median(rows, 'total_max_lock_wait_s'):>10}"
              f"{median(rows, 'total_p99_ms'):>9}")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--arms", default="expand-contract", help="expand-contract,naive")
    p.add_argument("--lock-timeouts", default="2s,0")
    p.add_argument("--reader-holds", default="0,15")
    p.add_argument("--probe-rates", default="20")
    p.add_argument("--replicates", type=int, default=3)
    p.add_argument("--seed", type=int, default=20261128)
    p.add_argument("--done-dir", default=None, help="skip runs that already succeeded here")
    p.add_argument("--out", default="plan.csv")
    c = sub.add_parser("collect")
    c.add_argument("campaign_dir")
    c.add_argument("--out", default="runs.csv")
    args = ap.parse_args()
    cmd_plan(args) if args.cmd == "plan" else cmd_collect(args)


if __name__ == "__main__":
    main()
