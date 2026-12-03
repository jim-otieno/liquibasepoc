# Confirmatory analysis of `main-2`

`confirmatory_all.csv`: the 42 pre-registered tests (H1: 18, H2: 24) on the complete
campaign (1,080 runs, 30 per cell, commit `f4715a1`, 0 runs with dropped requests).
Each row: stratum, the two groups compared, n, medians, two-sided Mann-Whitney U p,
Cliff's delta with its 95% bootstrap interval (10,000 resamples, seed 20261129), A12,
and `p_holm_all`, the Holm-adjusted p across all 42 tests together, as pre-registered.

Produced by `analysis/analyze.py` (unchanged from the registered commit):

    python analysis/analyze.py runs.csv --metric total_failed_requests \
        --by lock_timeout reader_hold_s probe_rate --out h1.csv
    python analysis/analyze.py runs.csv --metric total_failed_requests --group lock_timeout \
        --by arm reader_hold_s probe_rate --where reader_hold_s=15,60 --out h2.csv

then one Holm correction over the 42 p-values of h1.csv and h2.csv together.
Figure 3: `python analysis/figure_failed_requests.py runs.csv paper/figures/fig3_failed_requests.png`.

The raw `runs.csv` goes in the replication package (Zenodo), not in git.
