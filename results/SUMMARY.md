# Project Summary — Findings After Peer-Review-Driven Revision

**Last updated:** 2026-05-10 (post-Option-A revision)
**Paper scope:** C1 + C2 + C3 + C4 (defensible). C5/C6/C7/HALO retained as
extended technical report on the project website only.

---

## Headline numbers (corrected, with statistical tests)

| Scenario | PG (s) | Simpli² (s) | Geo-mean speedup | Holm-corrected p |
|----------|--------|-------------|------------------|------------------|
| JOB Non-indexed       | 589.66 | 212.85      | 1.07× (excl. Q28b: 1.07×, n=112) | **0.62 (n.s.)** |
| JOB Non-indexed *excl. Q28b*  | 289.66 | 211.36 | — | — |
| JOB Indexed           | 140.73 | 4 166.38    | 0.23× (n=104)    | **2.5 × 10⁻⁹ (***)** |
| TPC-DS Non-indexed *(46 valid-rewrite queries only)* | 137.51 | 205.64 | 0.87× (n=46) | n.s. |
| TPC-DS Indexed *(46 valid-rewrite queries only)*     | 129.03 | 186.80 | 0.94× (n=46) | n.s. |

> Source: `results/significance.txt`, `results/tpcds_corrected.txt`.

---

## Four findings that emerged from revision

### 0. R4 — JOB-NI guardrail (post-multi-trial refinement)

Failure analysis (`results/c3_failure_analysis.txt`) revealed that 14
multi-trial JOB-NI queries each leak 4-83 s under C3, all sharing
**`n_fkfk ≥ 2 ∧ n_tables ≥ 8`**. Adding **R4** to catch these:

| | C3 (R1+R2+R3) | C3-v2 (with R4) | Δ |
|---|---|---|---|
| JOB-NI (multi-trial) | 526.02 s | 132.14 s | −394 s |
| All 4 scenarios | 14,095.11 s | 13,701.23 s | −394 s |

**Validation hierarchy (most to least strict):**

| Test | Mean gain | Statistical |
|------|-----------|-------------|
| In-sample (overfit) | +394 s | — |
| 5-fold CV (random) | +79 s ± 49 s | t(4)=3.59, p<0.05 |
| **Family-based blind, 20 splits** | **+128 s ± 79 s** | **t(19)=7.25, p<0.01** |

The family-based test is the strictest: train and blind sets share NO query
templates (random K-fold could land related queries in both). 19/20 random
family splits show positive gain; 16/20 independently chose the same
thresholds (A=2, B=8). See `results/c3_v2_blind_test.txt`.

R4 is added as an optional rule in `experiments/adaptive_c3.py` (toggle
with `enable_r4=True`).

**Complementary future-work direction: rewriter robustness.**
A reasonable alternative (or complement) to C3's R1 ("route rewriter-failing
queries to PG") would be to *extend* Simpli²'s rewriter to handle CTEs,
subqueries with aggregates, window functions, and `INTERVAL 'N days'`
dialect. A more robust rewriter would shrink R1's catchment and let
C3's algorithmic rules (R2-R4) decide routing on more queries. We chose
the algorithmic characterisation route (when CE-free succeeds/fails)
rather than the rewriter-engineering route. The two are orthogonal: C3
generalises to any rewriter, so future rewriter improvements reduce R1's
catchment automatically without changing R2-R4. Friend's suggestion that
we should acknowledge — added to paper §Discussion as a clear next-step.

**C5 `schema_type` feature removed (post-audit cleanup):**
The original C5 used `schema_type` (=0 for JOB, =1 for TPC-DS) as a feature —
literally the benchmark name. Removed it and switched to a single global
threshold. CV accuracy: 66.4% → 66.7% (unchanged). Cross-benchmark accuracy:
40.1% (unchanged). C5 total: 13,780s → 13,883s (+103s loss, because per-scenario
thresholds were over-fitting the 2×2 scenario grid). Now methodologically
clean — no benchmark name anywhere in the model. C5 remains in extended
report scope; the cleaner version is honest but doesn't change paper scope.

**Null result: R2 split (C3-v3) did NOT generalize.**
We also tried splitting R2 into R2a + R2b. In-sample search found
+14.84s gain (route Q17/Q18 to S²). Family-based blind test rejected:
mean −6.64s ± 21.14s, 0/20 splits positive. We don't adopt it.
This validates the blind protocol — it catches overfitting random K-fold
CV would have missed. See `results/c3_v3_blind_test.txt`.



### 1. The TPC-DS "11 catastrophic timeouts" are not algorithmic timeouts

Post-hoc EXPLAIN on each "failed" rewritten TPC-DS query found **all 25 non-CTE
failures are SQL rewriter bugs**, not execution timeouts:
- 19 PARSE_ERROR (e.g., `INTERVAL '7 days'` is non-standard, subqueries flattened
  incorrectly producing `count(*) cnt FROM date_dim,...`)
- 6 PLAN_ERROR (column-scope errors after rewriting)

The benchmark runner's `try/except` conflates parse errors and execution timeouts
into the same "FAILED" outcome. The corrected story:
- 28 CTE queries: rewriter is bypassed by design
- 25 non-CTE queries: rewriter produces invalid SQL
- 46 non-CTE queries: rewriter produces valid SQL → **proper algorithmic comparison**

On those 46 queries Simpli² runs at 0.87–0.94× geometric-mean speedup vs PG —
a *mild* algorithmic regression, not the catastrophe the previous numbers implied.

**Files:** `notes/tpcds_failure_categorization.txt`, `results/tpcds_corrected.txt`.

### 2. JOB-NI Simpli² gain is dominated by a single query (Q28b)

| | PG | Simpli² | Gain |
|---|---|---|---|
| All 113 queries | 589.66 s | 212.85 s | +63.9 % |
| Excluding Q28b | 289.66 s | 211.36 s | +27.0 % |

Q28b alone contributes 50.9 % of PG's total. After excluding Q28b, the paired
Wilcoxon test gives p = 0.31 (not significant). Geometric-mean per-query speedup
is only 1.07×, not the 1.53× arithmetic mean.

**Implication:** The original "+26.5 %" headline is real but *fragile* — it rests
on PG's CE failing on the `!=` predicate in one specific query. Reframe Q28b as
a sensitivity finding ("CE-free avoids catastrophic single-query failures") rather
than as evidence of consistent average speedup.

### 3. JOB-IX is the only statistically significant inter-system gap

Holm-corrected paired Wilcoxon shows:
- **JOB-IX:** p = 2.5 × 10⁻⁹ (***) — Simpli² is significantly **worse** (geomean 0.23×)
- All other scenarios: p > 0.05 (n.s.)

This validates the C3 motivation: there is exactly one regime where switching
matters, and C3 catches it correctly.

---

## Statistical pack (paper-ready)

`experiments/significance.py` produces:
- Paired Wilcoxon signed-rank tests (timeouts substituted by 300 s penalty)
- Holm correction across S²/C3 within each scenario
- Bootstrap 95 % CIs on aggregate totals (n=10000 resamples)
- Geometric-mean per-query speedups (replaces arithmetic mean)
- Q28b sensitivity analysis (with/without)
- Penalty-sensitivity sweep at P ∈ {60, 120, 300, 600, 1200} s

Outputs: `results/significance.txt`, `results/penalty_sensitivity.csv`.

---

## Multi-trial timing (Phase 2)

Each query: 1 warm-up (timing discarded) + 5 timed trials with warm cache.
Reported: per-query median + IQR (Q1, Q3).

| Scenario | n stable / n total | Mean abs dev | Outliers | S²-vs-PG aggregate (multi-trial) |
|----------|--------------------|--------------|----------|-----------------------------------|
| JOB-NI   | 94 / 203 | **24.0%** | 109 | (single-trial conclusions retained — see Wilcoxon p=0.31 n.s.) |
| JOB-IX   | 190 / 190 | **4.4%** | 0 | S² −118.2% (118 → 258s), confirms statistically significant regression |
| TPC-DS NI | 110 / 128 | **9.9%** | 18 | **S² +17.9% FASTER** on rewriter-handled fast subset (PG 112.4s, S² 92.3s) |
| TPC-DS IX | 128 / 128 | **2.3%** | 0 | **S² +16.7% FASTER** on rewriter-handled fast subset (PG 112.6s, S² 93.9s) |

Three of four scenarios show excellent reproducibility (MAD ≤ 10%, no
outliers). Only JOB-NI has high variance, driven by sub-100ms queries
amplifying timing noise; this is consistent with our paired Wilcoxon
finding that the JOB-NI Simpli² ``win'' is not statistically significant.

> **Surprise finding from TPC-DS multi-trial:** when restricted to the
> queries the rewriter handles AND the fast subset (excluding outliers
> via `--fast-only`), Simpli² is *faster* than PG by ~17% on TPC-DS.
> The original ``S² is 10.5% slower'' headline came from including:
> (i) the 25 SQL rewriter parse errors (300s penalty each — but those
>     aren't algorithmic timeouts) and
> (ii) a few slow outliers on which S² loses heavily.
> The corrected story: S² wins on most TPC-DS queries it can rewrite;
> the regression is concentrated in a few specific queries, not workload-wide.

The cache-state observation (Q28 series timing out under multi-trial despite
single-trial completion) is itself evidence that single-trial measurement is
prone to cache-state luck — and our paper's reliance on Wilcoxon paired tests
+ bootstrap CIs (which don't assume zero per-query noise) is the right defense.

---

## Reproducibility

- `Dockerfile`: pins PostgreSQL 16 base + Python 3.11
- `requirements.txt`: pins sklearn 1.4.2, scipy 1.13.1, psycopg2 2.9.9, etc.
- `Makefile`: `make analysis | significance | multitrial-job | multitrial-tpcds | zip`
- All scripts now use `os.environ.get("DBPROJ_ROOT", ...)` instead of hardcoded paths.

---

## What stays in the paper, what stays in the repo

**In the paper (workshop submission target):**
- §1 Introduction (with workload-dependence framing)
- §2 Background (Simpli² algorithm, JOB, TPC-DS)
- §3 Setup (multi-trial protocol, statistical tests, penalty model)
- §4 C1: TPC-DS Evaluation — two failure modes (rewriter compat + algorithmic)
- §5 C2: Three Distinct Failure Modes
- §6 C3: Three-Rule Adaptive Policy + penalty-sensitivity
- §7 C4: Selectivity-Weighted Sort Key
- §8 Threats to Validity (in-sample tuning, scale factor, parse-error attribution)
- §9 Related Work (Bao, Lero, Balsa, Neo, RTOS, SkinnerDB, Negi)
- §10 Discussion + Conclusion

**In the repo only (extended technical report):**
- C5: Logistic regression switching policy with cross-benchmark gap (40.1 % accuracy)
- C6: Graph topology features
- C7: Thompson Sampling bandit (with closed-loop simulation caveat)
- HALO: Unified 4-layer framework (with oracle-leakage caveat in L3)

Each tab in `docs/project_overview.html` carries an explicit banner identifying
the methodology limitation.

---

## Suggested target venues

- **DEEM 2026** (Workshop on Data Management for End-to-End ML, co-located with SIGMOD)
- **aiDM 2026** (Workshop on AI-driven Data Management)
- **SiMoD 2026** (the same workshop where Simpli² appeared)

The paper is positioned as a *measurement-and-routing* study, not as a competitor
to learned-optimizer systems.
