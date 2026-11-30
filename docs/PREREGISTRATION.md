# Pre-registration: main campaign (`main-1`)

Draft for OSF (osf.io → Registries → "OSF Preregistration" template). Paste each
section into the matching field. Register **before** the main campaign starts and
record the registration's DOI in the paper. Pilot data (campaigns `pilot-campaign-1`
and `arms-2`, 28–29 November 2026) are reported separately as pilot data and are
not part of the confirmatory analysis.

## 1. Study information

**Title.** Lock-free by construction: a controlled experiment on phase-structured
expand-and-contract schema migrations under rolling deployment.

**Research questions.**

- RQ1. Does phase-structured expand/contract remove the failed requests that
  version incompatibility causes during a rolling deployment, compared with a
  naive one-release migration?
- RQ2. Does a bounded lock timeout remove the failed requests that lock queues
  cause, and does its effect depend on the migration strategy?

**Hypotheses** (alternatives; the nulls are "no difference").

- H1. Within each combination of lock timeout, contention and request rate, the
  naive arm has more failed requests per release than the expand/contract arm.
- H2a. Under contention (reader hold > 0), runs with a lock timeout (500 ms or
  2 s) have fewer failed requests per release than runs without one, within each arm.
- H2b. Without contention (reader hold = 0), the lock timeout has no effect on
  failed requests (equivalence; reported descriptively).
- H2c. Under contention, a 500 ms timeout has fewer failed requests than a 2 s
  timeout (the design rule: the lock timeout must sit well below the 2 s
  request-path timeout).
- H3. The failure counts of the two mechanisms add up: the interaction of arm and
  lock timeout on failed requests is small relative to the main effects.
  (Exploratory; no confirmatory test.)

## 2. Design

**Type.** Randomised full-factorial experiment; each run is one deployment of the
migration in a fresh database under live synthetic traffic.

**Factors and levels.**

| Factor | Levels |
|---|---|
| Arm | expand-contract; naive |
| Lock timeout | 0 (none); 500ms; 2s |
| Reader hold | 0; 15 s; 60 s (seconds a long reader holds after the DDL queues behind it) |
| Request rate | 20; 100 requests/s |

36 cells × 30 replicates = **1,080 runs**.

**Randomisation.** The run order is shuffled with a fixed seed by
`experiments/campaign.py plan` (`SEED` = [record the seed here before starting]).
Runs execute one at a time, in batches of `MAX_RUNS`, preserving that order.

**Blinding.** Not applicable (automated measurement); the analysis scripts are
fixed in this registration (commit [record the commit hash]).

## 3. Sampling

**Unit.** One run (one Jenkins build in a throwaway database).

**Sample size.** 30 runs per cell. Rationale: the pilot effects were large and
fully separated with 3 runs per cell (Cliff's δ = 1); 30 per cell gives narrow
confidence intervals for effect sizes and power above 0.99 for the primary
comparisons at α = 0.05 after Holm correction.

**Stopping rule.** The campaign stops when every planned run has succeeded. A run
whose build fails is re-run (the campaign resumes failed runs). Runs are excluded
only by the rules in section 5.

## 4. Variables

**Measured (per run, from `summary.csv`).**

- **Primary:** failed requests per release = `total_failed_requests` (whole build).
  A request fails when it errors, returns 5xx or gets no response within 2 s;
  404 counts as served.
- Secondary: blocked-session-seconds; longest lock wait; p99 latency of the
  schema-change phase (`expand` or `release`); schema-change phase duration;
  failed requests during the rolling restarts.

**Recorded with each run (`run-params.txt`):** commit, arm, factor levels, seed
rows, warm-up, instance classes, PostgreSQL version, `max_connections`, k6 VU limit.

## 5. Analysis plan

**Confirmatory tests.**

- H1: for each of the 18 combinations of lock timeout × reader hold × rate,
  Mann–Whitney U (two-sided), naive vs expand-contract.
- H2a: within each arm × rate, for reader hold 15 and 60 s, Mann–Whitney U of each
  timeout level (500ms, 2s) vs none.
- H2c: same strata, 500ms vs 2s.
- Holm correction across all confirmatory tests together, α = 0.05.

**Effect sizes.** Cliff's δ and Vargha–Delaney A12 for every comparison, with
95% bootstrap confidence intervals (10,000 resamples).

**Descriptive and exploratory.** Medians and IQRs per cell; H2b reported as the
median difference with its interval; H3 as the interaction contrast per
reader hold × rate stratum: (naive, none) − (naive, 2s) − (expand-contract, none)
+ (expand-contract, 2s), on cell medians, with a bootstrap interval (exploratory).

**Exclusions.**

- A run is excluded if `dropped_requests` > 0 for the whole build (k6 could not
  send all requests, so failures are undercounted). Excluded runs are re-run and
  the count is reported.
- A run is excluded if its build failed before the schema change (infrastructure
  failure). It is re-run.
- No other exclusions.

**Software.** `experiments/campaign.py collect`, then `analysis/analyze.py`
at the registered commit: Mann–Whitney U, global Holm, Cliff's δ with 95%
bootstrap intervals (10,000 resamples, seed 20261129), A12. The exact commands
for H1 and H2 are in the docstring of `analysis/analyze.py`. The exclusion
rules below are applied by the script.

## 6. Apparatus

- Amazon RDS for PostgreSQL 16, `db.m6g.large` (non-burstable), us-east-1.
- Jenkins controller on EC2 `m6i.large` (non-burstable).
- Application: Spring Boot 3.3, two instances behind nginx 1.27, Hikari pool 20 each.
- Load: k6 0.54, constant arrival rate, 60% reads / 30% inserts / 10% updates,
  2 s request timeout, VU limit max(200, 4 × rate).
- Migration tool: Liquibase Open Source 4.29.2 (Apache 2.0) in Docker.
- Data: 50,000 rows seeded per run; 60 s warm-up and 20 s steady window before
  the first schema change; app instances drained 3 s before each restart.

## 7. Other

Pilot results that motivated the hypotheses: a 12-run and a 24-run campaign on
burstable instances (`t3.medium`, `db.t3.micro`) at 20 requests/s. Naive releases
failed 322–364 requests without contention; expand/contract with a 2 s timeout
failed 0–2 in every condition; without a timeout under 15 s contention,
expand/contract failed 241–243.

## Amendment 1 (30 November 2026): load-generator fix and restart as `main-2`

**What happened.** The first batch of `main-1` (about 200 runs, 29 November 2026)
showed `dropped_requests` > 0 in every contended cell with a 2 s timeout or
no timeout: about one second of requests per run (≈ 20 at 20 req/s, ≈ 100 at
100 req/s), independent of the hold length. Cells with a 500 ms timeout or no
contention had none. k6 pre-allocated only max(20, rate) virtual users and
dropped requests while starting more when requests suddenly queued behind a
blocked DDL.

**Why it matters.** The pre-registered exclusion rule (section 5) excludes
these runs, and re-running them unchanged would drop requests again. The drops
fall unevenly across cells and would bias H2c (500 ms vs 2 s).

**Change.** `load/k6-availability.js` pre-allocates all virtual users
(`preAllocatedVUs = maxVUs = max(200, 4 × rate)`). Nothing else changes:
factors, measures, exclusions and analysis are as registered.

**Consequence.** The campaign restarts from zero as `main-2` at the commit that
contains this amendment, with the same design and a new seed. The `main-1`
batch is reported as pilot data, not used in the confirmatory analysis.
Its results that do not depend on dropped requests (for example, no drops and
0 failures in every 500 ms cell) are reported descriptively.
