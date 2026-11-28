#!/usr/bin/env python3
"""Inject a long-running reader during DDL (factor: contention).

Holds an open transaction that has read the customer table, so any DDL that
needs an exclusive lock must wait behind it. This is the lock-queue scenario
where naive migrations block all traffic and lock timeouts make the difference.

Two ways to hold:

    python experiments/long_reader.py --hold-s 30
        Fixed: hold for 30 s from the moment the read runs.

    python experiments/long_reader.py --hold-after-block-s 15 --out results/7/long_reader.txt
        Controlled (PostgreSQL only): hold until a session has queued behind
        this reader, then for 15 s more. The contention a DDL meets is then
        the same in every run, however long Liquibase takes to start. A DDL
        that times out and retries keeps meeting the reader until those 15 s
        are over. If nothing queues within --wait-for-block-s, the reader
        releases and records blocked=false.

--out writes key=value lines (timings in UTC) for the run's results.
Stop it early with SIGTERM: closing the connection releases the lock.
"""
from __future__ import annotations

import argparse
import time
from datetime import datetime, timezone
from pathlib import Path

import db

BLOCKED_BY_ME = "SELECT count(*) FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))"


def utc(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="milliseconds")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hold-s", type=float, default=30, help="fixed hold from the read (default mode)")
    ap.add_argument("--hold-after-block-s", type=float, default=None,
                    help="hold this long after a session first queues behind the reader (PostgreSQL)")
    ap.add_argument("--wait-for-block-s", type=float, default=180,
                    help="give up waiting for a blocked session after this long")
    ap.add_argument("--poll-ms", type=int, default=100)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    info: dict[str, object] = {}
    with db.connect() as conn:
        cur = conn.cursor()
        if db.kind() == "postgresql":
            cur.execute("SELECT pg_backend_pid()")
            info["reader_pid"] = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM customer")  # takes ACCESS SHARE (PG) for the whole transaction
        cur.fetchone()
        t_read = time.time()
        info["mode"] = "fixed"
        info["read_utc"] = utc(t_read)

        if args.hold_after_block_s is None or db.kind() != "postgresql":
            print(f"long_reader: holding transaction for {args.hold_s}s", flush=True)
            time.sleep(args.hold_s)
            info["hold_s"] = args.hold_s
        else:
            info["mode"] = "after-block"
            info["hold_after_block_s"] = args.hold_after_block_s
            print(f"long_reader: holding until a session queues behind pid {info['reader_pid']}, "
                  f"then {args.hold_after_block_s}s more", flush=True)
            # A second connection: pg_stat_activity is a per-transaction snapshot,
            # so polling from the holding transaction would never see a change.
            with db.connect(autocommit=True) as watch:
                wcur = watch.cursor()
                t_block = None
                deadline = t_read + args.wait_for_block_s
                while time.time() < deadline:
                    wcur.execute(BLOCKED_BY_ME, (info["reader_pid"],))
                    if wcur.fetchone()[0] > 0:
                        t_block = time.time()
                        break
                    time.sleep(args.poll_ms / 1000)
            if t_block is None:
                info["blocked"] = "false"
                print(f"long_reader: nothing queued within {args.wait_for_block_s}s", flush=True)
            else:
                info["blocked"] = "true"
                info["first_blocked_utc"] = utc(t_block)
                info["wait_before_block_s"] = round(t_block - t_read, 3)
                print(f"long_reader: a session queued after {t_block - t_read:.1f}s; "
                      f"holding {args.hold_after_block_s}s more", flush=True)
                time.sleep(max(0.0, t_block + args.hold_after_block_s - time.time()))
        conn.rollback()
        t_release = time.time()
        info["released_utc"] = utc(t_release)
        info["held_total_s"] = round(t_release - t_read, 3)

    print("long_reader: released", flush=True)
    if args.out:
        args.out.write_text("".join(f"{k}={v}\n" for k, v in info.items()))


if __name__ == "__main__":
    main()
