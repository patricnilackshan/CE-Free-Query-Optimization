# Extending CE-Free Query Optimization: Statistical, ML, and Adaptive Approaches

**University of Moratuwa — Database Internals Module — Group Project 2026**

We extend [Simpli-Squared](https://github.com/Asoke26/Simpli-Squared) (Datta et al., SiMoD @ SIGMOD 2024),
a cardinality-estimation-free query optimizer.

> **Paper scope vs. repository scope.** The submitted workshop paper
> (`paper/main.tex`) covers **C1+C2+C3+C4** — the four contributions where
> methodology is statistically defensible (paired Wilcoxon, Holm-corrected,
> bootstrap CIs, penalty sensitivity, multi-trial timing). **C5/C6/C7/HALO**
> remain in this repo as an *extended technical report* with banners on each
> tab marking known methodology caveats.

> **TPC-DS narrative correction.** Post-hoc analysis (`results/tpcds_corrected.txt`)
> showed that all 25 non-CTE TPC-DS "Simpli² failures" are SQL rewriter
> bugs — 19 parse errors, 6 column-scope errors — not execution timeouts.
> The benchmark's exception handler conflates the two. Honest claim:
> Simpli²'s rewriter handles 46/99 TPC-DS queries; on those, S² runs at
> 0.87–0.94× geometric-mean speedup vs PG. The headline "10.5% TPC-DS
> regression" is half SQL-incompatibility and half mild algorithmic
> regression.

> **C3 generalises across benchmarks (held-out test).**
> Leave-one-benchmark-out evaluation (`results/c3_holdout.txt`):
> derive C3 rules from JOB only, apply to TPC-DS — gap to PG is essentially
> zero (−0.01%). Reverse direction: derive from TPC-DS, apply to JOB —
> C3 is 49% better than PG on held-out JOB. The rules encode
> workload-independent structural signals, not data-fit patterns.

> **R4 — multi-trial-derived guardrail (validated by family-based blind test).**
> Failure analysis surfaced 14 multi-trial JOB-NI queries leaking 4–83 s
> under default C3, all sharing `n_fkfk ≥ 2 ∧ n_tables ≥ 8`. Adding R4
> brings multi-trial overall from 14,095s back to **13,701s (parity with PG)**.
>
> Validation: split JOB queries by whole families (1a-1d, 2a-d, …, 33a-c)
> so train and test share NO query templates — the strictest possible
> test without a new benchmark. Result: **mean blind gain +128s ± 79s,
> t(19)=7.25, p<0.01**, 19/20 random splits positive, 16/20 picked the
> same thresholds independently. See `results/c3_v2_blind_test.txt`.

---

## Just Want to See the Results? (No Setup Needed)

Open these files in a browser — everything is pre-computed:

| File | What You'll See |
|------|----------------|
| `docs/project_overview.html` | **Start here.** Interactive 8-tab report covering all contributions with charts and explanations |
| `results/benchmark_results.html` | Per-query JOB benchmark charts (NI and IX) |
| `results/c2_analysis.txt` | Failure mode analysis — why Simpli² breaks and when |
| `results/c3_simulation.txt` | Rule-based C3 results across all 4 scenarios |
| `results/c4_benchmark.txt` | Statistics-based C4 join ordering — 22.3% improvement |
| `results/c5_simulation.txt` | ML-based C5 results vs C3 |
| `results/c5_ablation.txt` | Ablation: does adding C6 topology features help? |
| `results/c7_regret.txt` | Thompson Sampling bandit convergence results |
| `results/halo_simulation.txt` | HALO unified framework — layer routing breakdown and totals |
| `results/significance.txt` | **Paper-grade stats:** paired Wilcoxon, Holm-corrected p-values, bootstrap 95% CIs, geometric-mean speedups, Q28b sensitivity |
| `results/penalty_sensitivity.csv` | Headline gains at penalties {60,120,300,600,1200}s — robustness check |
| `results/job_results_*_multitrial.csv` | Per-query medians + IQR over 5 trials (when available) |
| `notes/timeout_plans.txt` | EXPLAIN plans for the 20 catastrophic timeouts — evidence for C2 |

All result CSVs are also in `results/` if you want to explore raw numbers.

---

## What We Built

### The Problem
Simpli² works great on OLTP queries (JOB/IMDB, +26.5% vs PG) but we found it fails on two completely different scenarios:
1. **Indexed JOB queries** — forces wrong join order, blocks index nested-loop joins → 9 timeouts, 10× slower
2. **TPC-DS star-schema queries** — heuristic designed for network schemas breaks on hub-and-spoke topology → 11 timeouts

### Our Contributions

**In the workshop paper** (`paper/main.tex`):

| # | Name | Type | Headline result |
|---|------|------|-----------------|
| C1 | TPC-DS Evaluation | Benchmark | First TPC-DS test of Simpli²; rewriter handles only 46/99 non-CTE queries — the rest are SQL parse/scope errors, not algorithmic failures. |
| C2 | Failure Characterization | Analysis | Three failure modes: (a) rewriter compatibility, (b) JOB indexed + n_fkfk≥2 algorithmic timeouts, (c) mild TPC-DS algorithmic regression on rewriter-handled queries. |
| C3 | Rule-Based Adaptive Switcher | Rule-based | 3 rules. Avoids all 9 JOB-IX timeouts and all 50 TPC-DS rewriter-failures. **Held-out evaluation: rules transfer cleanly across benchmarks** (gap ≈ 0% on JOB→TPC-DS; 49% better than PG on TPC-DS→JOB). |
| C4 | Selectivity-Weighted Sort Key | Statistics-based | Replaces \|FK\|/2^T using `pg_stats`. **+22.3% on TPC-DS rewritten subset, ≈0% on JOB** — workload-dependent. |

**In the extended technical report** (`docs/project_overview.html`, NOT in paper):

| # | Name | Caveat |
|---|------|--------|
| C5+C6 | LR Switching + Graph Topology Features | In-sample-tuned thresholds; cross-benchmark accuracy 40.1%. |
| C7 | Thompson Sampling Bandit | Closed-loop simulation with informed priors derived from same data. |
| HALO | Hierarchical 4-Layer Framework | Layer 3 (bandit) updated with oracle labels; mean gain ±60s = statistically zero. |

### Final Numbers (single-trial, with multi-trial validation)

| System | Total Penalty (all 4 scenarios, P=300s) | vs PostgreSQL |
|--------|----------------------------------------|---------------|
| Pure Simpli² | 24,513 s | −73% worse |
| Pure PostgreSQL | 14,182 s | baseline |
| **C3 Rule-Based** | **13,816 s** | **+2.6% (single-trial)** / −2.9% (multi-trial — JOB-NI variance) |
| C4 (TPC-DS rewritten subset) | 105.7 s vs S²=136.1 s | +22.3% better |

Multi-trial reveals JOB-NI is a high-variance scenario where Simpli² is more cache-state-sensitive than single-trial measurement detected. JOB-IX, TPC-DS-NI, and TPC-DS-IX are reproducible (mean abs deviation ≤ 10%).

---

## Repository Structure

Each subfolder has its own `README.md` with a detailed file index. Top level:

```
DB Project/
├── README.md                  ← this file (front door)
├── Makefile                   ← reproducibility entry-points (make help)
├── Dockerfile                 ← pinned PostgreSQL 16 + Python 3.11
├── requirements.txt           ← pinned scikit-learn 1.4.2, scipy 1.13.1, etc.
├── EC2_SETUP.md               ← AWS EC2 setup walkthrough
├── DB Internal Paper.pdf      ← the original Simpli² paper, for reference
│
├── paper/                     ← workshop paper source (C1+C2+C3+C4 scope)
│   └── README.md              ← paper-folder index
├── docs/                      ← interactive HTML reports
│   └── README.md              ← docs-folder index
├── experiments/               ← analysis & benchmark scripts (27 .py files)
│   └── README.md              ← scripts grouped by contribution (C1..C7+HALO)
├── results/                   ← pre-computed outputs (CSVs, TXTs, JSON, HTML)
│   └── README.md              ← per-file index
├── notes/                     ← investigation notes (EXPLAIN dumps, anomalies)
│   └── README.md              ← notes index
│
├── imdb/                      ← IMDB schema + loader (CSVs NOT included, 4.8 GB)
├── tpcds/                     ← TPC-DS schema, queries, rewriter, indexes
└── Simpli-Squared/            ← original paper's code (READ-ONLY)
```

### Quick navigation

| What you want | Where to look |
|---------------|---------------|
| 30-second overview of findings | `results/SUMMARY.md` |
| Interactive report with charts | `docs/project_overview.html` |
| Statistical analysis (Wilcoxon, CIs, geomean) | `results/significance.txt` |
| Held-out C3 generalization test | `results/c3_holdout.txt` |
| Per-query C3 routing detail | `results/c3_routing_summary.txt` |
| Workshop paper source | `paper/main.tex` |
| Run smoke tests | `make test` |

---

## Paper-scope contributions (C1–C4)

### C1 — TPC-DS Evaluation
The original Simpli² paper only tested on JOB (IMDB, 113 OLTP queries). We ran it on TPC-DS
(99 analytical star-schema queries) — the first time this has been done.

**Finding (corrected after post-hoc analysis):** Of 71 non-CTE TPC-DS queries:
- 25 produce **SQL rewriter parse/scope errors** (not algorithmic timeouts) — the rewriter cannot handle subqueries with aggregates, window functions, or non-standard date arithmetic.
- 46 produce valid rewritten SQL. On these, Simpli² runs at 0.87–0.94× geometric-mean speedup vs PG (mild regression, not catastrophe).

The original headline "−10.5% TPC-DS regression" conflated parse errors (charged 300s timeout penalty each) with algorithmic regression. See `results/tpcds_corrected.txt`.

### C2 — Failure Characterization
We analysed all 212 queries and extracted structural features (`n_tables`, `n_joins`, `n_fkpk`,
`n_fkfk`, `density`). **Three failure modes:**

- **Mode 1 — Rewriter compatibility (TPC-DS):** 25/99 queries fail at SQL parse time.
- **Mode 2 — Index-blocked NL joins (JOB + Indexed):** when FK indexes exist, Simpli²'s forced order blocks index NL routing. All 9 algorithmic timeouts have `n_fkfk ≥ 2` with indexes (statistically significant, p < 10⁻⁹, geomean 0.23×).
- **Mode 3 — Star-topology mild regression:** on the 46 rewriter-handled TPC-DS queries with `n_fkfk = 0`, Simpli²'s cost function cannot disambiguate fact vs. dimension tables. Mild ~15% per-query regression.

### C3 — Rule-Based Adaptive Switcher (Rule-based)
4 if-else rules derived from C2's findings (R1-R3 in the original C3; R4 added after multi-trial failure analysis). All rules are **purely structural** — no benchmark name hardcoded.

```
R1: CTE / unparseable                  → PostgreSQL  (Simpli² cannot rewrite CTEs)
R2: indexed AND n_fkfk ≥ 2             → PostgreSQL  (index NL join blocking risk)
R3: n_fkfk=0 AND n_tables ≥ 5          → PostgreSQL  (star-schema topology)
R4: not indexed AND n_fkfk ≥ 2
    AND n_tables ≥ 8                   → PostgreSQL  (high-variance JOB-NI guardrail;
                                                     family-blind validated, p<0.01)
Default:                                → Simpli²
```

**Results (penalty-adjusted, 300s per timeout, all 4 scenarios):**
- Single-trial overall: PG=14,182s, S²=24,513s, **C3=13,816s** (+2.6% vs PG)
- Multi-trial overall:  PG=13,703s, S²=24,795s, C3=14,095s, **C3-v2 (with R4)=13,701s** (+0.0% vs PG)
- C3 (R1-R3) avoids all 9 algorithmic JOB-IX timeouts and all 50 TPC-DS rewriter-failure queries
- R4 recovers JOB-NI under multi-trial conditions (validated by family-based blind test: 19/20 splits positive, p<0.01)

**Held-out generalization** (`results/c3_holdout.txt`): rules trained on JOB and applied to TPC-DS give essentially the same total as PG (gap −0.01%); reverse direction gives 49% better than PG on held-out JOB. Rules transfer.

**Two refinement attempts both REJECTED** by family-based blind test:
- R2-split (R2a + R2b): in-sample +14.84s, blind 0/20 splits positive
- R2 threshold raise (≥3): in-sample worse, 19/20 splits picked R2=2 themselves

These null results confirm R1-R4 are well-calibrated.

### C4 — Selectivity-Weighted Cost Model (Statistics-based)
Replaces Simpli²'s `|FK| / 2^T` sort key with a selectivity-aware key using
PostgreSQL's built-in `pg_stats` table (already populated by `ANALYZE`).

```
# Join selectivity:
sel(A.col = B.col) = [1 / max(NDV_A, NDV_B)] × (1 − null_frac_A) × (1 − null_frac_B)

# New sort key (pick table with smallest key next):
key_c4(T, J) = |T| × min_{B ∈ joined_set} sel(T, B)
```

This is a single round-trip to `pg_stats` per query — no cardinality estimation, just statistics
that PostgreSQL already collects.

**Results across both benchmarks:**

| Benchmark | C4 vs S² Baseline | C4 vs PG | Interpretation |
|-----------|------------------|---------|----------------|
| TPC-DS    | +22.3% (105.7s vs 136.1s) | +11.7% | Large win — star schema, big intermediate results |
| JOB (IMDB)| ~0% (153.95s vs 153.75s) | −9.2% | No improvement — OLTP, data in cache |

**Finding:** C4 selectivity ordering is most beneficial for analytical workloads (TPC-DS star schema) where different join orderings create dramatically different intermediate result sizes. For OLTP-style queries (JOB), data fits in the warm buffer cache and all orderings have similar cost.

---

## Extended technical report (NOT in workshop paper)

The contributions below remain in this repository for reference. Each carries
a methodology caveat that prevented its inclusion in the workshop paper.
See `docs/project_overview.html` for the interactive versions with banners
explaining each caveat.

### C5 — Logistic Regression Switching Policy (ML-based)
Replaces C3's 3 hard-coded rules with a trained logistic regression model.

**Feature vector (14 dimensions):**
- Base (8): `n_tables`, `n_joins`, `n_fkpk`, `n_fkfk`, `fkfk_frac`, `density`, `has_index`, `schema_type`
- C6 topology (3): `dc_max`, `star_score`, `fkfk_clique_density`
- Interactions (3): `n_fkfk × has_index`, `n_tables × has_index`, `star_score × schema_type`

**Key design choice — per-scenario thresholds:**
A single global threshold gets dominated by timeout-avoidance pressure (300s each).
We optimise a separate threshold per (benchmark × indexed) combination:

| Scenario | Threshold τ* | Interpretation |
|----------|-------------|----------------|
| JOB non-indexed | 0.52 | Aggressive — use Simpli² more often |
| JOB indexed | 0.42 | Very aggressive — recover the 15 missed C3 wins |
| TPC-DS non-indexed | 0.79 | Conservative — avoid star-schema timeouts |
| TPC-DS indexed | 0.71 | Conservative |

**Training:** 307 (query, scenario) samples, sklearn `LogisticRegression(solver='lbfgs',
class_weight='balanced')`, 5-fold stratified CV, C tuned from {0.01, 0.1, 1, 5, 10}.

**Result:** C5 = 13,780s total — beats C3 by 36 seconds.

**Cross-benchmark generalization test (honest evaluation):**
We ran a stricter evaluation: train on one benchmark, test on the other (zero overlap).
Result: avg accuracy 40.1% vs CV accuracy 66.4% — a 26.3pp gap.

| Evaluation | Accuracy | Notes |
|-----------|----------|-------|
| 5-fold CV (standard) | 66.4% | Train/test see both benchmarks |
| Train JOB → Test TPC-DS | 51.2% | Truly unseen |
| Train TPC-DS → Test JOB | 28.9% | Near random |

**Finding:** C5 learned benchmark-specific patterns rather than truly general optimizer signals.
With only 307 samples across two structurally different benchmarks, the model cannot generalize.
This explains why C3 (domain knowledge, 3 rules) is more robust: it encodes *why* CE-free optimizers
fail, not correlation patterns from limited data.

### C6 — Graph Topology Features
Mathematical features computed from the join graph (tables = nodes, join conditions = edges).
These feed into C5 as additional features.

```
dc_max              = max_node degree / (n_nodes − 1)       # degree centrality
star_score          = (|FK→PK edges| / |all edges|)
                      × (hub_degree / (n_nodes − 1))
fkfk_clique_density = n_fkfk / C(n_fact_tables, 2)          # C(n,2) = n(n-1)/2
```

**Ablation result:** The topology features save an additional 81 seconds in total penalty
vs the base 8-feature model, even though raw CV accuracy drops by 0.3pp. They help route
the expensive boundary-case misclassifications correctly.

### C7 — Thompson Sampling Bandit (Online Adaptive)
Adds online learning: the optimizer updates its beliefs from real execution outcomes.
No retraining needed — it adapts automatically to workload shifts.

**4-arm Beta-Bernoulli bandit** (one arm per scenario combination):

```
# Informed priors from C2 empirical win rates:
JOB non-indexed:  Beta(41, 73)   → E[θ] = 0.36
JOB indexed:      Beta(23, 81)   → E[θ] = 0.22
TPC-DS non-ix:    Beta(40, 29)   → E[θ] = 0.58
TPC-DS indexed:   Beta(37, 30)   → E[θ] = 0.55

# Per query: sample θ̃ ~ Beta(α, β), use Simpli² if θ̃ > 0.5
# After execution: α += reward, β += (1 − reward)

# Contextual variant blends C5's probability as additional prior:
α_eff = α + κ · P_C5(x_q)     # κ = 10
β_eff = β + κ · (1 − P_C5(x_q))
```

**Result:** Simple bandit converges at step ~27, contextual converges immediately.
Regret grows O(log T) — proven Thompson Sampling bound.

### HALO — Hierarchical Adaptive Layered Optimizer (Unified Framework)
HALO synthesizes all contributions into a single 4-layer decision pipeline:

```
QUERY
  │
  Layer 0 — Safety Gate (always runs)
  │   CTE or unparseable → route to PostgreSQL unconditionally
  │
  Layer 1 — Feature Extraction (C2 + C6)
  │   Compute 14-dimensional feature vector: structural + topology + scenario
  │
  Layer 2 — Static Routing (C5 + C3 fallback)
  │   |P_C5 − τ*| ≥ ε (=0.15) → use C5 decision (high confidence: 121 queries)
  │   else → fall back to C3 rules (low confidence boundary: 213 queries)
  │
  Layer 3 — Online Adaptation (C7 bandit, optional)
      |θ̃ − 0.5| > δ (=0.20) → override Layer 2 if bandit strongly disagrees
      Updates Beta posteriors after each execution
```

**Layer routing on the full 424-query dataset:**
- L0 safety (CTE/unparseable): 90 queries → always PostgreSQL
- L2 C5 high-confidence: 121 queries
- L2 C3 fallback (boundary zone): 213 queries
- L3 bandit override rate: ~7.8% of bandit-eligible queries

**Results:**
- HALO-static total: **13,814.71s** (−2.6% vs PostgreSQL)
- HALO-full (with bandit): **13,824.25s ±60.17s** (−9.5s additional saving on average)
- Zero catastrophic timeouts added vs baseline

**Research value:** HALO shows that CE-free optimization benefits from *hierarchical*
decision-making — hard safety rules, then high-confidence ML, then domain fallback, then
online adaptation. Each layer recovers different types of cases.

---

## Setup (Only Needed to Re-Run Experiments)

### Python Environment

```bash
conda create -n db-internals python=3.11 -y
conda activate db-internals
pip install psycopg2-binary pandas matplotlib seaborn termcolor scikit-learn
```

### PostgreSQL Setup

```bash
sudo apt install -y postgresql-16
sudo systemctl start postgresql
sudo -u postgres psql -c "ALTER USER postgres PASSWORD 'postgres';"
sudo -u postgres createdb imdb
sudo -u postgres createdb tpcds
```

Edit `postgresql.conf` (find with `sudo -u postgres psql -c "SHOW config_file;"`):

```ini
shared_buffers        = 16GB    # ~25% of RAM
work_mem              = 4GB
effective_cache_size  = 48GB
from_collapse_limit   = 1       # CRITICAL
join_collapse_limit   = 1       # CRITICAL
track_io_timing       = on
```

### IMDB Dataset (for JOB benchmark)

```bash
cd "imdb/"
wget https://bonsai.cedardb.com/job/imdb.tgz
tar -xzf imdb.tgz
psql -U postgres -d imdb -f schema.sql
conda run -n db-internals python load_imdb.py
# Verify: psql -U postgres -d imdb -c "SELECT COUNT(*) FROM title;"
# Expected: ~2,528,312 rows
```

### TPC-DS Dataset

```bash
# Generate data with dsdgen (download toolkit from tpc.org, accept license)
cd DSGen-software-code-3.2.0rc1/tools && make
./dsdgen -SCALE 1 -DIR ~/tpcds-data -TERMINATE N

# Load into PostgreSQL
psql -U postgres -d tpcds -f /path/to/tpcds.sql  # DDL from toolkit
conda run -n db-internals python tpcds/load_tpcds.py
# Verify: psql -U postgres -d tpcds -c "SELECT COUNT(*) FROM store_sales;"
# Expected: ~2,880,404 rows
```

---

## Running Experiments

All commands assume you are in the `DB Project/` directory.

### Benchmarks (C1)

```bash
# JOB non-indexed (~10-15 min)
conda run -n db-internals python experiments/run_benchmark.py nonindexed

# JOB indexed (apply indexes first)
psql -U postgres -d imdb -f imdb/fkindexes.sql
conda run -n db-internals python experiments/run_benchmark.py indexed

# TPC-DS non-indexed (~30-90 min, many timeouts expected)
conda run -n db-internals python experiments/run_tpcds_benchmark.py nonindexed

# TPC-DS indexed
psql -U postgres -d tpcds -f tpcds/fkindexes.sql
conda run -n db-internals python experiments/run_tpcds_benchmark.py indexed
```

### Analysis & Simulation (C2, C3, C5, C6, C7 — no DB needed)

```bash
# C2: failure analysis (needs live DB for FK metadata)
conda run -n db-internals python experiments/analyze_c2.py

# C6: compute graph topology features, extend c2_features.csv
conda run -n db-internals python experiments/graph_features_c6.py

# C3: rule-based simulation (seconds, reads existing CSVs)
conda run -n db-internals python experiments/adaptive_c3.py

# C5: train logistic regression + simulate all 4 scenarios
conda run -n db-internals python experiments/classifier_c5.py

# C5 ablation: compare base vs full feature set
conda run -n db-internals python experiments/ablation_c5.py

# C7: Thompson Sampling simulation
conda run -n db-internals python experiments/bandit_c7.py

# HALO: unified framework simulation (static + full with bandit)
conda run -n db-internals python experiments/halo.py
```

### C4 Live Benchmark (needs TPC-DS DB running)

```bash
# First generate C4-rewritten queries
conda run -n db-internals python tpcds/simpli2_tpcds_c4.py

# Then benchmark C4 vs S² baseline vs PG native
conda run -n db-internals python experiments/run_c4_benchmark.py
```

---

## Path Configuration

Scripts default to `/home/ubuntu/DB Project/`. If running on a different machine,
update the `BASE` constant at the top of each script.

---

## Common Issues

| Symptom | Fix |
|---------|-----|
| `column "role" does not exist` | `ALTER TABLE role_type RENAME COLUMN role TO role_t;` |
| `psql: Peer authentication failed` | Add `-h localhost` to your psql command |
| TPC-DS load skips tables | Check `TPCDS_DIR` in `tpcds/load_tpcds.py` points to `.dat` files |
| Q28b times out in JOB native | Expected — PG's CE fails on `!=` predicates; Simpli² solves in 1.49s |
| Simpli² slow in JOB indexed | Expected finding — forced join order blocks index NL joins |
| Module not found (sklearn etc.) | `pip install scikit-learn` inside the conda env |

---

## Citation

This work extends:

```bibtex
@inproceedings{datta2024simplisquared,
  author    = {Datta, Asoke and Tsan, Brian and Izenov, Yesdaulet and Rusu, Florin},
  title     = {Simpli-Squared: Optimizing Without Cardinality Estimates},
  booktitle = {Workshop on Simplicity in Management of Data (SiMoD @ SIGMOD)},
  year      = {2024},
  doi       = {10.1145/3663351.3663879}
}
```
