#!/usr/bin/env python3
"""Mutation evaluation of the phase linter (RQ3).

Starting from the reference changelog (0 findings), each mutation operator
injects one known defect into one changeset at a time, at every changeset
where the operator applies (its "sites"). The linter is run on each mutant;
a mutant is DETECTED when the expected rule fires. Two control groups:

  safe     correct, lock-safe changes added to the changelog: must produce
           no ERROR (false-positive check);
  blind    real defects a static check of the changelog cannot see (a timeout
           value, a table rewrite hidden in a default, an unbatched UPDATE):
           expected to be missed, reported as the linter's limits.

    python tools/phase-linter/mutation_eval.py [--out paper/analysis/linter_mutation.csv]

Exit code 1 if any in-scope mutant is missed or any safe mutant is flagged.
"""
from __future__ import annotations

import argparse
import copy
import csv
import shutil
import sys
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import yaml

import phase_lint

REPO = Path(__file__).resolve().parents[2]
CHANGELOG = REPO / "db" / "changelog"
MASTER = "db.changelog-master.yaml"

PG_TIMEOUT = {"sql": {"dbms": "postgresql", "sql": "SET lock_timeout = '${lock_timeout}'"}}
ORA_TIMEOUT = {"sql": {"dbms": "oracle", "sql": "ALTER SESSION SET ddl_lock_timeout = ${ddl_lock_timeout}"}}


def sql(text: str, dbms: str = "postgresql") -> dict:
    return {"sql": {"dbms": dbms, "sql": text}}


# ------------------------------------------------------------ changelog model
class Tree:
    """A copy of db/changelog in a temp dir, with its release files parsed."""

    def __init__(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="lintmut-"))
        shutil.copytree(CHANGELOG, self.dir / "changelog")
        self.root = self.dir / "changelog"
        self.files = {p: yaml.safe_load(p.read_text(encoding="utf-8"))
                      for p in sorted((self.root / "releases").rglob("*.yaml"))
                      if "baseline" not in p.parts[-2] and "naive" not in p.parts[-2]}

    def changesets(self) -> list[tuple[Path, int, dict]]:
        out = []
        for p, doc in self.files.items():
            for i, e in enumerate(doc["databaseChangeLog"]):
                if "changeSet" in e:
                    out.append((p, i, e["changeSet"]))
        return out

    def write(self) -> None:
        for p, doc in self.files.items():
            p.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")

    def master(self) -> dict:
        return yaml.safe_load((self.root / MASTER).read_text(encoding="utf-8"))

    def write_master(self, doc: dict) -> None:
        (self.root / MASTER).write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")

    def lint(self) -> list[phase_lint.Finding]:
        return phase_lint.lint(self.root / MASTER)

    def close(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)


def label(cs: dict) -> str:
    return str(cs.get("labels", ""))


def has_ddl(cs: dict) -> bool:
    return any(isinstance(c, dict) and "sql" in c and "lock_timeout" in str(c["sql"].get("sql", ""))
               for c in cs.get("changes") or [])


# ------------------------------------------------------------ operators
@dataclass
class Op:
    id: str
    category: str            # unsafe | warning | safe | blind
    description: str
    expected: str | None     # rule expected to fire (None for safe and blind)
    applies: Callable[[dict], bool]
    mutate: Callable[[dict, list[dict]], None]   # (target changeset, all changesets)


def append(*changes: dict) -> Callable[[dict, list[dict]], None]:
    def f(cs: dict, _all: list[dict]) -> None:
        cs.setdefault("changes", []).extend(copy.deepcopy(list(changes)))
    return f


def any_site(cs: dict) -> bool:
    return True


def not_contract(cs: dict) -> bool:
    return label(cs) != "contract"


def drop_timeouts(cs: dict, _all: list[dict]) -> None:
    cs["changes"] = [c for c in cs["changes"]
                     if not (isinstance(c, dict) and "sql" in c and "lock_timeout" in str(c["sql"].get("sql", "")))]


def drop_key(key: str) -> Callable[[dict, list[dict]], None]:
    def f(cs: dict, _all: list[dict]) -> None:
        cs.pop(key, None)
    return f


def set_key(key: str, value) -> Callable[[dict, list[dict]], None]:
    def f(cs: dict, _all: list[dict]) -> None:
        cs[key] = value
    return f


def duplicate_id(cs: dict, all_cs: list[dict]) -> None:
    other = next(c["id"] for c in all_cs if c["id"] != cs["id"])
    cs["id"] = other


def contract_continue(cs: dict, _all: list[dict]) -> None:
    for p in cs.get("preConditions") or []:
        if isinstance(p, dict) and "onFail" in p:
            p["onFail"] = "CONTINUE"


def long_timeout(cs: dict, _all: list[dict]) -> None:
    for c in cs["changes"]:
        if isinstance(c, dict) and "sql" in c:
            c["sql"]["sql"] = str(c["sql"]["sql"]).replace("${lock_timeout}", "60s")


def unbatched_backfill(cs: dict, _all: list[dict]) -> None:
    cs["changes"] = [sql("UPDATE customer SET full_name = customer_name WHERE full_name IS NULL")]


def new_changeset(cs_id: str, phase: str, changes: list[dict], **extra) -> dict:
    body = {"id": cs_id, "author": "mut", "labels": phase,
            "preConditions": [{"onFail": "HALT" if phase == "contract" else "MARK_RAN"},
                              {"tableExists": {"tableName": "customer"}}],
            "changes": changes,
            "rollback": [sql("SELECT 1")]}
    body.update(extra)
    return body


ADD_COL = {"addColumn": {"tableName": "customer", "columns": [{"column": {"name": "nickname", "type": "VARCHAR(50)"}}]}}

OPS: list[Op] = [
    # --- unsafe: lock safety
    Op("U01", "unsafe", "Plain createIndex (blocks writes while it builds)", "locking-ddl", any_site,
       append({"createIndex": {"tableName": "customer", "indexName": "mut_ix", "columns": [{"column": {"name": "created_at"}}]}})),
    Op("U02", "unsafe", "CREATE INDEX without CONCURRENTLY in SQL", "locking-ddl", any_site,
       append(PG_TIMEOUT, sql("CREATE INDEX mut_ix ON customer (created_at)"))),
    Op("U03", "unsafe", "CREATE INDEX CONCURRENTLY inside a transaction", "concurrently-in-txn",
       lambda cs: cs.get("runInTransaction") is False and "CONCURRENTLY" in str(cs.get("changes")),
       drop_key("runInTransaction")),
    Op("U04", "unsafe", "Lock timeout removed from a DDL changeset", "lock-timeout", has_ddl, drop_timeouts),
    Op("U05", "unsafe", "CHECK constraint validated in one step", "locking-ddl", any_site,
       append(PG_TIMEOUT, sql("ALTER TABLE customer ADD CONSTRAINT mut_ck CHECK (email <> '')"))),
    Op("U06", "unsafe", "Foreign key added and validated in one step", "locking-ddl", any_site,
       append(PG_TIMEOUT, {"addForeignKeyConstraint": {"baseTableName": "customer", "baseColumnNames": "id",
                                                         "referencedTableName": "customer", "referencedColumnNames": "id",
                                                         "constraintName": "mut_fk"}})),
    Op("U07", "unsafe", "addNotNullConstraint (full scan under exclusive lock)", "locking-ddl", any_site,
       append(PG_TIMEOUT, {"addNotNullConstraint": {"tableName": "customer", "columnName": "email", "columnDataType": "VARCHAR(320)"}})),
    Op("U08", "unsafe", "addUniqueConstraint (index built under lock)", "locking-ddl", any_site,
       append(PG_TIMEOUT, {"addUniqueConstraint": {"tableName": "customer", "columnNames": "email", "constraintName": "mut_uq"}})),
    # --- unsafe: compatibility
    Op("U09", "unsafe", "renameColumn (breaks version N-1)", "breaking-change", any_site,
       append(PG_TIMEOUT, {"renameColumn": {"tableName": "customer", "oldColumnName": "email", "newColumnName": "mail", "columnDataType": "VARCHAR(320)"}})),
    Op("U10", "unsafe", "RENAME COLUMN in SQL", "breaking-change", any_site,
       append(PG_TIMEOUT, sql("ALTER TABLE customer RENAME COLUMN email TO mail"))),
    Op("U11", "unsafe", "modifyDataType (table rewrite, breaks N-1)", "breaking-change", any_site,
       append(PG_TIMEOUT, {"modifyDataType": {"tableName": "customer", "columnName": "email", "newDataType": "TEXT"}})),
    Op("U12", "unsafe", "ALTER COLUMN ... TYPE in SQL", "breaking-change", any_site,
       append(PG_TIMEOUT, sql("ALTER TABLE customer ALTER COLUMN email TYPE TEXT"))),
    Op("U13", "unsafe", "dropColumn outside the contract phase", "destructive-outside-contract", not_contract,
       append(PG_TIMEOUT, {"dropColumn": {"tableName": "customer", "columnName": "email"}})),
    Op("U14", "unsafe", "DROP COLUMN in SQL outside contract", "destructive-outside-contract", not_contract,
       append(PG_TIMEOUT, sql("ALTER TABLE customer DROP COLUMN email"))),
    Op("U15", "unsafe", "TRUNCATE outside contract", "destructive-outside-contract", not_contract,
       append(PG_TIMEOUT, sql("TRUNCATE customer"))),
    # --- unsafe: process
    Op("U16", "unsafe", "Phase label missing", "phase-label", any_site, drop_key("labels")),
    Op("U17", "unsafe", "Two phase labels on one changeset", "phase-label", any_site, set_key("labels", "expand, contract")),
    Op("U18", "unsafe", "Label outside the phase model", "phase-label", any_site, set_key("labels", "release")),
    # Not applied to tag-only changesets: Liquibase rolls back tagDatabase by
    # itself, so the linter rightly does not require an explicit rollback there.
    Op("U19", "unsafe", "Explicit rollback missing", "rollback",
       lambda cs: not all(isinstance(c, dict) and "tagDatabase" in c for c in cs.get("changes") or []),
       drop_key("rollback")),
    Op("U20", "unsafe", "Changeset id duplicated", "duplicate-id", any_site, duplicate_id),
    # --- warnings
    Op("W01", "warning", "SET NOT NULL without a validated CHECK", "set-not-null", any_site,
       append(PG_TIMEOUT, sql("ALTER TABLE customer ALTER COLUMN email SET NOT NULL"))),
    Op("W02", "warning", "Contract precondition does not halt", "contract-guard",
       lambda cs: label(cs) == "contract", contract_continue),
    Op("W03", "warning", "Preconditions removed from expand or contract", "preconditions",
       lambda cs: label(cs) in ("expand", "contract") and "preConditions" in cs, drop_key("preConditions")),
    # --- blind spots (expected to be missed)
    Op("B01", "blind", "NOT NULL column with a volatile default (table rewrite)", None, lambda cs: label(cs) == "expand",
       append({"addColumn": {"tableName": "customer", "columns": [{"column": {"name": "mut_ts", "type": "TIMESTAMP",
               "defaultValueComputed": "clock_timestamp()", "constraints": {"nullable": False}}}]}})),
    Op("B02", "blind", "Lock timeout present but far too long (60 s)", None, has_ddl, long_timeout),
    Op("B03", "blind", "Backfill as one unbatched UPDATE", None, lambda cs: label(cs) == "migrate-inline", unbatched_backfill),
]

SAFE: list[tuple[str, str, dict]] = [
    ("S01", "Nullable column with a lock timeout (metadata-only)",
     new_changeset("safe-01", "expand", [PG_TIMEOUT, ORA_TIMEOUT, copy.deepcopy(ADD_COL)])),
    ("S02", "Column with a constant default (metadata-only on PostgreSQL 11+)",
     new_changeset("safe-02", "expand", [PG_TIMEOUT, ORA_TIMEOUT, {"addColumn": {"tableName": "customer", "columns": [
         {"column": {"name": "tier", "type": "INT", "defaultValueNumeric": 0}}]}}])),
    ("S03", "CREATE INDEX CONCURRENTLY outside a transaction",
     new_changeset("safe-03", "expand", [PG_TIMEOUT, sql("CREATE INDEX CONCURRENTLY IF NOT EXISTS safe_ix ON customer (created_at)"),
                                         ORA_TIMEOUT, sql("CREATE INDEX safe_ix ON customer (created_at) ONLINE", "oracle")],
                   runInTransaction=False)),
    ("S04", "CHECK constraint added NOT VALID",
     new_changeset("safe-04", "harden", [PG_TIMEOUT, sql("ALTER TABLE customer ADD CONSTRAINT safe_ck CHECK (email <> '') NOT VALID"),
                                         ORA_TIMEOUT, sql("ALTER TABLE customer ADD CONSTRAINT safe_ck CHECK (email <> '') ENABLE NOVALIDATE", "oracle")])),
    ("S05", "VALIDATE CONSTRAINT as its own step",
     new_changeset("safe-05", "harden", [sql("ALTER TABLE customer VALIDATE CONSTRAINT customer_full_name_nn")])),
    ("S06", "Foreign key added NOT VALID",
     new_changeset("safe-06", "harden", [PG_TIMEOUT, sql("ALTER TABLE customer ADD CONSTRAINT safe_fk FOREIGN KEY (id) REFERENCES customer (id) NOT VALID"),
                                         ORA_TIMEOUT, sql("ALTER TABLE customer ADD CONSTRAINT safe_fk FOREIGN KEY (id) REFERENCES customer (id) ENABLE NOVALIDATE", "oracle")])),
    ("S07", "Drop column in the contract phase",
     new_changeset("safe-07", "contract", [PG_TIMEOUT, sql("ALTER TABLE customer DROP COLUMN email"),
                                           ORA_TIMEOUT, sql("ALTER TABLE customer SET UNUSED (email)", "oracle")])),
    ("S08", "Batched backfill as an inline changeset",
     new_changeset("safe-08", "migrate-inline", [sql("UPDATE customer SET full_name = customer_name WHERE id IN (SELECT id FROM customer WHERE full_name IS NULL LIMIT 5000)")])),
    ("S09", "Tag-only migrate gate",
     new_changeset("safe-09", "migrate", [{"tagDatabase": {"tag": "safe-tag"}}])),
]


def errors(findings) -> set[str]:
    return {f.rule for f in findings if f.severity == "ERROR"}


def rules(findings) -> set[str]:
    return {f.rule for f in findings}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)

    base = Tree()
    baseline = base.lint()
    base.close()
    if baseline:
        print("reference changelog is not clean:", *baseline, sep="\n  ")
        return 1

    rows = []
    for op in OPS:
        probe = Tree()
        sites = [(p, i, cs["id"]) for p, i, cs in probe.changesets() if op.applies(cs)]
        probe.close()
        for p_rel, idx, cs_id in sites:
            t = Tree()
            path = t.root / p_rel.relative_to(p_rel.parents[2])
            all_cs = [cs for _, _, cs in t.changesets()]
            target = t.files[path]["databaseChangeLog"][idx]["changeSet"]
            op.mutate(target, all_cs)
            t.write()
            found = t.lint()
            t.close()
            got = rules(found)
            detected = op.expected in got if op.expected else bool(errors(found))
            rows.append({"operator": op.id, "category": op.category, "description": op.description,
                         "expected_rule": op.expected or "", "site": cs_id,
                         "detected": detected, "rules_fired": ";".join(sorted(got))})

    for sid, desc, cs in SAFE:
        t = Tree()
        expand = next(p for p in t.files if p.name == "01-expand.yaml" and "1.1" in p.parts[-2])
        t.files[expand]["databaseChangeLog"].append({"changeSet": copy.deepcopy(cs)})
        t.write()
        found = t.lint()
        t.close()
        rows.append({"operator": sid, "category": "safe", "description": desc, "expected_rule": "",
                     "site": cs["id"], "detected": bool(errors(found)), "rules_fired": ";".join(sorted(rules(found)))})

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)

    by_op = defaultdict(list)
    for r in rows:
        by_op[(r["operator"], r["category"], r["description"], r["expected_rule"])].append(r)
    print(f"{'op':<5}{'category':<9}{'rule':<29}{'flagged':>9}  description")
    for (oid, cat, desc, rule), rs in by_op.items():
        print(f"{oid:<5}{cat:<9}{rule:<29}{sum(r['detected'] for r in rs):>4}/{len(rs):<4}  {desc}")
        for r in rs:
            if (cat in ("unsafe", "warning") and not r["detected"]) or (cat == "safe" and r["detected"]):
                print(f"       {'MISSED' if cat != 'safe' else 'FALSE ALARM'} at {r['site']}: fired {r['rules_fired'] or 'nothing'}")

    def tally(cat):
        rs = [r for r in rows if r["category"] == cat]
        return sum(r["detected"] for r in rs), len(rs)

    u, w, s, b = tally("unsafe"), tally("warning"), tally("safe"), tally("blind")
    print(f"\nunsafe mutants detected:  {u[0]}/{u[1]} ({100*u[0]/u[1]:.1f}%) across {len({r['operator'] for r in rows if r['category']=='unsafe'})} operators")
    print(f"warning mutants flagged:  {w[0]}/{w[1]}")
    print(f"safe mutants flagged (false alarms): {s[0]}/{s[1]}")
    print(f"blind-spot mutants flagged: {b[0]}/{b[1]} (expected 0: outside what a static check can see)")
    return 0 if (u[0] == u[1] and w[0] == w[1] and s[0] == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
