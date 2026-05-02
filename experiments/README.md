# `experiments/` — Analysis & Benchmark Scripts

All scripts read paths from `$DBPROJ_ROOT` (defaults to `/home/ubuntu/DB Project`).
Run with: `conda run -n db-internals python experiments/<script>.py`.
Benchmarks that hit PostgreSQL need the database loaded
(see top-level README and `EC2_SETUP.md`).

---

## C1 — Benchmarks (live, hit DB)

| Script | What it does |
|--------|--------------|
| `run_benchmark.py` | Single-trial JOB benchmark. Args: `nonindexed` / `indexed`. |
| `run_tpcds_benchmark.py` | Single-trial TPC-DS benchmark. |
| `run_benchmark_multitrial.py` | Multi-trial (1 warm-up + N timed) for JOB or TPC-DS. Has `--fast-only` mode that skips queries known to time out. |

## C2 — Failure Characterization

| Script | What it does |
|--------|--------------|
| `analyze_c2.py` | Extracts per-query structural features (n_tables, n_fkfk, density, etc.) and identifies failure modes. |
| `graph_features_c6.py` | C6 graph-topology features (degree centrality, star score, FK-FK clique density). |
| `categorize_failures.py` | Classifies the 25 TPC-DS Simpli² ``failures'' as PARSE_ERROR / PLAN_ERROR / TIMEOUT_LIKELY. |
| `tpcds_corrected.py` | Recomputes TPC-DS S² vs PG comparison restricted to the 46 rewriter-handled queries. |

## C3 — Adaptive Routing (paper-scope)

The current C3 has 4 rules: R1 (CTE/parse-error → PG), R2 (indexed + n_fkfk≥2 → PG), R3 (n_fkfk=0 + n_tables≥5 → PG), R4 (not indexed + n_fkfk≥2 + n_tables≥8 → PG, optional via `enable_r4=True`). All purely structural — no benchmark hardcoded.

| Script | What it does |
|--------|--------------|
| `adaptive_c3.py` | C3 simulation using single-trial timings. Produces `c3_simulation.{csv,txt}`. |
| `adaptive_c3_multitrial.py` | Same simulation using multi-trial unified medians. Reports both C3 (R1+R2+R3) and C3-v2 (with R4). |
| `c3_holdout.py` | Leave-one-benchmark-out cross-evaluation. Produces `c3_holdout.txt`. |
| `c3_routing_breakdown.py` | Per-query routing trace — which rule fired for each query. Produces `c3_routing_breakdown.csv` and `c3_routing_summary.txt`. |

### C3 — Iteration history (failure analysis + rule refinement)

| Script | What it does | Outcome |
|--------|--------------|---------|
| `c3_failure_analysis.py` | Failure analysis: identifies queries where C3 leaks vs the oracle. Produces `c3_failure_analysis.{csv,txt}`. | Found 14 multi-trial JOB-NI queries with `n_fkfk≥2 ∧ n_tables≥8` pattern → motivated R4. |
| `c3_v2_eval.py` | Grid-search R4 thresholds on full data. | Found best (A=2, B=8). |
| `c3_v2_holdout.py` | 5-fold CV held-out evaluation of R4. | Mean +79s ± 49s, t(4)=3.59, p<0.05. |
| `c3_v2_blind_test.py` | **Family-based blind test for R4** (stricter). | Mean +128s ± 79s, t(19)=7.25, **p<0.01**. **R4 adopted.** |
| `c3_v3_explore.py` | Grid-search R2-split (R2a + R2b). | In-sample +14.84s. |
| `c3_v3_blind_test.py` | Family-based blind test for R2-split. | **Rejected**: 0/20 splits positive, p>0.10. |
| `c3_r2_threshold_test.py` | Test R2 threshold raise (≥3 instead of ≥2). | **Rejected**: in-sample worse (−14.32s), 19/20 splits picked R2=2 themselves. |
| `c3_clean_r3_test.py` | Test dropping `is_tpcds` from R3 (methodology cleanup). | **Adopted**: 0/20 splits worse, 6/20 better. R3 now benchmark-agnostic. |
| `methodology_audit.py` | Systematic search for hardcoded benchmarks/magic-numbers. Produces `methodology_audit.txt`. | Found 5 issues; 2 fixed (R3, R4 cleanup), 3 documented (C5/C7/HALO extended-report limitations). |

## C4 — Selectivity Cost Model

| Script | What it does |
|--------|--------------|
| `cost_model_c4.py` | C4 sort key implementation (StatsCache + selectivity weighting). Library used by the rewriter. |
| `run_c4_benchmark.py` | C4 benchmark on TPC-DS rewritten subset. Produces `c4_benchmark.{csv,txt}`. |
| `run_c4_job_benchmark.py` | C4 benchmark on JOB. Produces `c4_job_benchmark.{csv,txt}`. |

## Statistical Rigor

| Script | What it does |
|--------|--------------|
| `significance.py` | Paired Wilcoxon, Holm correction, bootstrap 95% CI, geomean speedups, Q28b sensitivity, penalty sweep. Single-trial. |
| `significance_multitrial.py` | Same analyses on multi-trial unified medians. |
| `merge_multitrial.py` | Combines single + multi-trial CSVs into per-query unified files; reports variance summary. |

## Investigations (mechanism / debugging)

| Script | What it does |
|--------|--------------|
| `explain_timeouts.py` | EXPLAIN plans for the 20 catastrophic timeouts (9 JOB-IX + 11 TPC-DS NI). Produces `notes/timeout_plans.txt`. |
| `q14a_cache_state.py` | EXPLAIN ANALYZE of Q14a in two cache states to identify the plan-mechanism difference. Produces `notes/q14a_cache_state.txt`. |

## Extended Technical Report (NOT in workshop paper)

These scripts implement C5, C6, C7, and HALO — the ML/online-adaptive variants. Each has known methodology caveats documented in the paper and HTML banners. They are kept for reference but excluded from the headline paper claims.

| Script | What it does |
|--------|--------------|
| `classifier_c5.py` | C5 logistic regression switcher with per-scenario thresholds. |
| `ablation_c5.py` | C5 base-features vs full-features ablation. |
| `cross_benchmark_c5.py` | C5 cross-benchmark generalization test (the 26.3pp gap). |
| `bandit_c7.py` | C7 Thompson Sampling bandit simulation. |
| `halo.py` | HALO unified 4-layer framework simulation. |
| `combined_c4c5.py` | One-off ablation combining C4 sort key with C5 routing. |

## Reproducibility / Hygiene

| Script | What it does |
|--------|--------------|
| `smoke_test.py` | Invariant checks across artefacts (`make test`). 29 checks, must pass for releases. |
| `setup_db.sh` | DB setup helper (reference only). |

---

## Conventions

- Hardcoded paths: replaced with `os.environ.get("DBPROJ_ROOT", ...)` everywhere.
- Random seed: `42` in scripts that use NumPy/scikit-learn randomness.
- Timeout: `QUERY_TIMEOUT_SEC = 300` in benchmark runners; `TIMEOUT_S = 300` for penalty in simulators.
- Queries with `n_fkfk = None` (parser failed) are routed to PG by C3's R1.
- All paper-scope C3 rules (R1-R4) are **purely structural** — no benchmark name hardcoded anywhere.
