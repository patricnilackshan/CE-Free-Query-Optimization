# `results/` — Experiment Outputs

All files committed; no setup needed to read them.

---

## Start here

| File | What you'll see |
|------|-----------------|
| **`SUMMARY.md`** | Master findings document. Read this first. |
| **`significance.txt`** | Paired Wilcoxon, Holm-corrected p-values, bootstrap 95% CIs, geomean speedups, Q28b sensitivity, penalty sweep. |
| **`significance_multitrial.txt`** | Same analyses on multi-trial unified medians. |
| **`tpcds_corrected.txt`** | Corrected TPC-DS analysis: 25 ``timeouts'' are SQL rewriter parse errors, not algorithmic. On the 46 rewriter-handled queries, S² geomean ≈ 0.87×–0.94×. |
| **`c3_holdout.txt`** | Held-out C3 evaluation showing rules transfer across benchmarks (gap ≈ 0% on JOB→TPC-DS). |
| **`methodology_audit.txt`** | Systematic search for hardcoded benchmarks / magic constants. Found 5 issues; 2 fixed (R3, R4 → benchmark-agnostic), 3 documented as limitations. |
| **`benchmark_results.html`** | Interactive per-query JOB charts (open in browser). |

---

## C1 — Live benchmarks (single-trial)

| File | Description |
|------|-------------|
| `job_results_nonindexed.csv` | JOB NI per-query timing |
| `job_results_indexed.csv` | JOB IX per-query timing |
| `tpcds_results_nonindexed.csv` | TPC-DS NI per-query timing |
| `tpcds_results_indexed.csv` | TPC-DS IX per-query timing |

## C1 — Multi-trial benchmarks (5 trials, warm cache)

| File | Description |
|------|-------------|
| `job_results_nonindexed_multitrial.csv` | JOB NI: median + IQR + 5 trials per query |
| `job_results_nonindexed_multitrial_resume.csv` | Continuation of the JOB-NI run after process restart |
| `job_results_indexed_multitrial.csv` | JOB IX (--fast-only) |
| `tpcds_results_nonindexed_multitrial.csv` | TPC-DS NI (--fast-only) |
| `tpcds_results_indexed_multitrial.csv` | TPC-DS IX (--fast-only) |
| `*_unified.csv` | Merge of single-trial + multi-trial: median where multi-trial succeeded, single-trial fallback otherwise |
| `multitrial_summary.txt` | Variance summary across all 4 scenarios |

## C2 — Failure characterization

| File | Description |
|------|-------------|
| `c2_features.csv` | Per-query structural features (n_tables, n_fkfk, density, etc.) for all 212 queries |
| `c2_features_extended.csv` | + C6 graph-topology columns (dc_max, star_score, fkfk_clique_density) |
| `c2_analysis.txt` | Full text analysis identifying the failure modes |

## C3 — Rule-based routing (paper-scope)

| File | Description |
|------|-------------|
| `c3_simulation.csv` / `.txt` | C3 simulation on single-trial data |
| `c3_simulation_multitrial.csv` / `.txt` | C3 + C3-v2 (with R4) simulation on multi-trial data |
| `c3_routing_breakdown.csv` | Per-query routing detail (424 rows): which rule fired, time saved |
| `c3_routing_summary.txt` | Aggregated counts per rule |
| `c3_holdout.txt` | Leave-one-benchmark-out evaluation showing C3 rules transfer cleanly |
| `c3_failure_analysis.csv` / `.txt` | Per-query leak analysis — where C3 underperforms vs oracle. Drove R4 design. |

## C3 — Rule iterations / null results

| File | Description | Outcome |
|------|-------------|---------|
| `c3_v2_eval.txt` | R4 grid search on full data | Best (A=2, B=8) |
| `c3_v2_holdout.txt` | R4 5-fold CV | +79s ± 49s, p<0.05 |
| `c3_v2_blind_test.txt` | **R4 family-based blind test** | **+128s ± 79s, p<0.01 → R4 adopted** |
| `c3_v3_explore.txt` | R2-split (R2a + R2b) grid search | In-sample +14.84s |
| `c3_v3_blind_test.txt` | R2-split family-based blind test | 0/20 splits positive → **rejected** |
| `c3_r2_threshold_test.txt` | R2=3 threshold test | In-sample worse, 19/20 picked R2=2 → **rejected** |
| `c3_clean_r3_test.txt` | R3 cleanup (drop `is_tpcds` hardcode) | 0/20 splits worse, 6/20 better → **adopted** (R3 now benchmark-agnostic) |

## C4 — Selectivity cost model

| File | Description |
|------|-------------|
| `c4_benchmark.csv` / `.txt` | TPC-DS C4 benchmark (41 rewritten queries; +22.3% over S² baseline) |
| `c4_job_benchmark.csv` / `.txt` | JOB C4 benchmark (~0% effect; cache-locality dominates) |

## Statistical rigor

| File | Description |
|------|-------------|
| `significance.txt` | Single-trial Wilcoxon + bootstrap + geomean + Q28b + penalty sweep |
| `significance_multitrial.txt` | Multi-trial variant of the above |
| `penalty_sensitivity.csv` | Headline gains at penalty ∈ {60, 120, 300, 600, 1200}s |
| `penalty_sensitivity_multitrial.csv` | Multi-trial penalty sweep |

## Methodology audit

| File | Description |
|------|-------------|
| `methodology_audit.txt` | Systematic search for hardcoded benchmark names, magic-number thresholds, query-specific assumptions. |

---

## Extended technical report (NOT in workshop paper)

| File | Description |
|------|-------------|
| `c5_simulation.csv` / `.txt` | Logistic regression switching policy results |
| `c5_model.json` | Trained C5 model weights + per-scenario thresholds |
| `c5_ablation.txt` | C5 base vs full feature-set ablation |
| `cross_benchmark_c5.txt` | C5 cross-benchmark generalization (40.1% accuracy — the 26.3pp gap) |
| `c7_regret.txt` | Thompson Sampling bandit convergence |
| `c7_regret_simple.csv`, `c7_regret_contextual.csv` | C7 per-step regret traces |
| `halo_simulation.csv` / `.txt` | HALO unified 4-layer framework simulation |
| `combined_c4c5.txt` | One-off ablation: C4 sort key combined with C5 routing |

---

## Subdirectories

- **`logs/`** — Raw run logs from benchmark scripts (excluded from ZIP, listed in `.gitignore`). Useful for debugging unexpected query timings.

---

## Conventions

- Timing files use seconds (float).
- Empty cells (`,,`) indicate timeout or query failure.
- `cte_query` column in TPC-DS files: `True` means the query has a CTE; both PG and S² execute identical SQL.
- Multi-trial CSV columns: `query, mode, t_warmup, t1..t5, median, q1, q3, iqr, n_valid`.
- C3 routing CSV columns: `benchmark, scenario, query_id, has_cte, n_fkfk, n_tables, rule, rule_label, decision, pg_s, s2_s, c3_s, fallback_used, saving_vs_pure_s2_s, saving_vs_pure_pg_s`.
- All C3 rules (R1-R4) are purely structural — no benchmark name appears in any rule definition.
