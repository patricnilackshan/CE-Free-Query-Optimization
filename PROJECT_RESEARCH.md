# DB Internals Project — Research Documentation
**University of Moratuwa | CSE | 8th Semester | Database Internals Module**
**Group Project (5 Members) | 8-Week Timeline**

---

## Table of Contents
1. [Selected Paper](#1-selected-paper)
2. [Paper Explanation — Simpli-Squared](#2-paper-explanation--simpli-squared)
3. [Key Results from Original Paper](#3-key-results-from-original-paper)
4. [Research Landscape — What Exists](#4-research-landscape--what-exists)
5. [Identified Gaps — What Has NOT Been Done](#5-identified-gaps--what-has-not-been-done)
6. [Our Contribution](#6-our-contribution)
7. [Implementation Plan](#7-implementation-plan)
8. [8-Week Timeline](#8-8-week-timeline)
9. [Work Division (5 Members)](#9-work-division-5-members)
10. [Hardware Utilization](#10-hardware-utilization)
11. [References](#11-references)

---

## 1. Selected Paper

| Field | Details |
|-------|---------|
| **Title** | Simpli-Squared: Optimizing Without Cardinality Estimates |
| **Authors** | Asoke Datta, Brian Tsan, Yesdaulet Izenov, Florin Rusu |
| **Institution** | University of California, Merced |
| **Venue** | SiMoD @ SIGMOD 2024 (2nd Workshop on Simplicity in Management of Data) |
| **Year** | June 2024 |
| **DOI** | https://dl.acm.org/doi/10.1145/3663351.3663879 |
| **GitHub** | https://github.com/Asoke26/Simpli-Squared |
| **arXiv** | https://arxiv.org/abs/2111.00163 |

---

## 2. Paper Explanation — Simpli-Squared

### 2.1 The Core Problem

Every database query optimizer needs to decide **join order** — which tables to join first when executing a multi-table query. To do this, optimizers traditionally rely on **cardinality estimates**: predictions of how many rows an operation will produce.

```
Example:
  SELECT * FROM movies m
  JOIN actors a ON m.id = a.movie_id
  JOIN ratings r ON m.id = r.movie_id

  Optimizer must decide:
    Option A: (movies ⋈ actors) ⋈ ratings
    Option B: movies ⋈ (actors ⋈ ratings)

  A wrong choice = large intermediate results = slow query
```

**The problem:** Cardinality estimates are often wildly wrong because they assume:
- **Uniformity** — data is evenly distributed (it usually isn't)
- **Independence** — attributes don't correlate (they often do)
- **Inclusion** — join values always overlap (not guaranteed)

### 2.2 The Research Question

> *If cardinality estimates are so unreliable, what if we skip them entirely?
> How bad could the performance actually be?*

### 2.3 What Simpli-Squared Is

A **graph-based query optimizer** that uses only two inputs:

| Input | Description |
|-------|-------------|
| **Join type** | Is this a 1:many (PK/FK) or many:many (FK/FK) join? |
| **Raw table sizes** | Actual row counts — NOT estimates |

**Key insight:** Many-to-many (FK/FK) joins between large fact tables are the main cause of bad query plans. Simply avoiding them is more effective than complex estimation.

### 2.4 The Algorithm

#### Non-Indexed Setting
1. Identify all FK (fact) tables in the join graph
2. Sort them by raw cardinality (smallest first)
3. For each FK table, attach its adjacent PK (dimension) tables
4. Result: a **bushy tree** join plan

#### Indexed Setting
Different cost formula — switches to **left-deep trees** to maximize index utilization:

```
Cost formula:

  Non-indexed:   C(FK_m) = |FK_m|

  Indexed:       C(FK_m) = |FK_m| / 2^T

  Where:
    |FK_m|  = cardinality (row count) of the FK table
    T       = number of adjacent PK tables
    2^T     = penalty: more PK neighbors → lower cost → join earlier
```

The formula is entirely statistics-free. No histograms, no samples, no sketches.

### 2.5 How It Is Applied

Simpli-Squared works as a **query rewriter** — it does not modify the database engine. It takes a SQL query, determines the optimal join order using the algorithm above, and rewrites the SQL with explicit JOIN ordering hints that PostgreSQL (or another DB) then executes.

```
Input SQL  →  Simpli² rewriter  →  Rewritten SQL with explicit join order  →  DB Engine
```

### 2.6 Why It Works — The Core Insight

When thousands of random join plans are generated for a query, they naturally cluster into two groups:

```
BAD cluster:   Plans that start with FK/FK (many-to-many) joins
               → Creates HUGE intermediate result sets
               → Most expensive plans

GOOD cluster:  Plans that avoid FK/FK joins at the start
               → Small intermediate results
               → Fast execution

Simpli-Squared structurally avoids FK/FK joins by design
→ It automatically lands in the GOOD cluster without needing estimates
```

---

## 3. Key Results from Original Paper

### 3.1 Experimental Setup

| Component | Details |
|-----------|---------|
| **Benchmark** | Join Order Benchmark (JOB) — 113 queries |
| **Dataset** | IMDB (Internet Movie Database) — skewed, correlated |
| **Databases** | PostgreSQL, DuckDB, MonetDB, HEAVY.AI |
| **Baselines** | PostgreSQL native, Pessimistic, Simplicity, COMPASS, TrueCard (oracle) |
| **Hardware** | Not specified in paper — multi-core server |

### 3.2 Non-Indexed Results (PostgreSQL)

| Method | Total Execution Time | Notes |
|--------|---------------------|-------|
| TrueCard (oracle) | ~225s | Uses actual cardinalities |
| **Simpli-Squared** | **285s** | No estimates at all |
| COMPASS | 303s | Uses Fast-AGMS sketches |
| Pessimistic | 300s | Uses Count-Min sketches |
| PostgreSQL native | 350s | Full cardinality estimation |

**Finding:** Simpli-Squared (no estimates) outperforms PostgreSQL (full estimates) by ~20%.

### 3.3 Indexed Results (PostgreSQL)

| Method | Runtime vs TrueCard | Cost vs TrueCard |
|--------|--------------------|--------------------|
| TrueCard | 1.0× (baseline) | 1.0× |
| PostgreSQL native | 1.88× slower | 1.13× higher |
| **Simpli-Squared** | **3.02× slower** | **4.05× higher** |

**Finding:** When indexes are available, cardinality estimates do matter more. This is the primary weakness of Simpli-Squared.

### 3.4 Parallel Execution (1 → 5 Threads)

| Setting | Effect of Parallelism |
|---------|----------------------|
| Non-indexed | 100% of queries improve by 40–94% |
| Indexed | Mixed — 62% of PostgreSQL queries get SLOWER (nested loops don't parallelize) |

**Finding:** In parallel non-indexed settings, CE-based and no-CE approaches converge — estimates become nearly irrelevant.

### 3.5 In-Memory Database Results

| Database | Default Optimizer | Simpli-Squared |
|----------|------------------|---------------|
| DuckDB | 30.38s | 37.87s |
| MonetDB | 114.46s | **88.79s** ← wins |
| HEAVY.AI | >4744s | **282.50s** ← massive improvement |

### 3.6 Comparison of Methods

| Method | Statistics Used | Uses Estimates | Join Graph Use | Approach |
|--------|----------------|---------------|----------------|---------|
| PostgreSQL | Histograms, heavy hitters | All joins | Minimal | Native optimizer |
| Pessimistic | Count-Min sketches | Many-to-many | Join type | Estimate injection |
| Simplicity | Table sizes, heavy hitters | All joins | Join type | Query rewriting |
| COMPASS | Fast-AGMS sketches | All joins | Graph-based | Query rewriting |
| **Simpli-Squared** | **Table sizes only** | **None** | **Join type** | **Query rewriting** |
| TrueCard | True cardinalities | All joins | Minimal | Oracle baseline |

---

## 4. Research Landscape — What Exists

### 4.1 Simpli-Squared Related Papers

| Paper | Year | Venue | What It Does |
|-------|------|-------|-------------|
| Simpli-Squared (original arXiv) | 2021 | arXiv | Initial version |
| Analyzing CE vs no-CE | 2023 | arXiv | Extended comparison study |
| Simpli-Squared (published) | 2024 | SIGMOD SiMoD | Workshop paper |
| PLANSIEVE | Jan 2025 | arXiv | Real-time suboptimal plan detection |
| Asoke Datta PhD Dissertation | Feb 2025 | UC Merced | Full thesis covering Simpli² + PLANSIEVE |

### 4.2 What PLANSIEVE Is (and Is NOT)

**PLANSIEVE is NOT an improvement to Simpli-Squared's join ordering.**

| | Simpli-Squared | PLANSIEVE |
|-|----------------|-----------|
| **Problem** | How to ORDER joins without CE | How to DETECT if a plan is bad |
| **Approach** | Statistics-free join ordering | Incremental cardinality refinement |
| **Benchmarks** | JOB (IMDB) | JOB-LIGHT-SCALE, STATS-CEB-SCALE |
| **Output** | A query execution plan | A binary: "this plan is suboptimal or not" |

They are separate contributions that happen to come from the same research group.

### 4.3 GitHub Repository Status

| Item | Status |
|------|--------|
| URL | https://github.com/Asoke26/Simpli-Squared |
| Language | Python |
| Commits | 25 |
| Benchmark support | **JOB only** |
| TPC-DS support | **None** |
| Cost formula variants | **None** |

---

## 5. Identified Gaps — What Has NOT Been Done

These are the confirmed open research questions as of February 2026:

### Gap 1 — No TPC-DS / TPC-H Evaluation ⭐ (Primary Contribution)

```
JOB benchmark characteristics:
  - IMDB dataset (movie database)
  - High skew, high attribute correlation
  - Designed specifically to challenge cardinality estimators
  - 113 queries, up to 28 joins

TPC-DS characteristics (NOT TESTED):
  - Data warehouse workload
  - 99 queries
  - Different schema (star + snowflake)
  - Less correlation than IMDB
  - Industry-standard benchmark

TPC-H characteristics (NOT TESTED):
  - Classical OLAP benchmark
  - 22 queries
  - Well-known schema
  - Commonly used in industry

Research question:
  Does Simpli-Squared still outperform PostgreSQL's CE-based optimizer
  on standard industry benchmarks where data is less skewed?
```

**Status: No published paper has tested this. Confirmed open gap.**

### Gap 2 — Cost Formula Alternatives Not Explored

```
Original indexed formula:   Cost = |FK| / 2^T

The paper provides NO justification for using 2^T specifically.
The paper tests NO alternative formulas.

Untested variants:
  C1 = |FK| / 2^T      ← original (baseline)
  C2 = |FK| / T        ← linear penalty
  C3 = |FK| / T²       ← quadratic penalty
  C4 = |FK| / e^T      ← natural exponential
  C5 = |FK| * log(1/T) ← logarithmic

Research question:
  Which cost formula produces the best join ordering
  across JOB and TPC-DS workloads?
```

**Status: Not explored in any published paper. Confirmed open gap.**

### Gap 3 — Thread Scaling Study is Incomplete

```
Original paper:
  Machine:    28-core server
  Test range: 1 → 5 threads only
  Claim:      "beyond 5 threads improvement is negligible"
  Evidence:   NOT SHOWN — they never actually measured it

Our hardware:
  Machine:    Intel i7 14th gen (20 threads)
  Test range: 1 → 20 threads

Research question:
  Where does the actual scaling curve flatten?
  Does Simpli² benefit differently from parallelism vs PostgreSQL native?
```

**Status: Never fully measured. Confirmed open gap.**

### Gap 4 — No Study on Cyclic Join Graphs

```
Simpli-Squared assumes:   Acyclic join graphs (star/snowflake schemas)
JOB benchmark has:        Mostly acyclic joins

Real-world queries:       Can have cyclic joins (foreign key cycles)
Cyclic example:           A → B → C → A

Research question:
  How does Simpli-Squared degrade on cyclic join graphs?
  Can the algorithm be extended to handle cycles?
```

**Status: Not addressed. More complex — optional contribution.**

---

## 6. Our Contribution

### Project Title
**"Evaluating and Extending Simpli-Squared: Statistics-Free Query Optimization on Diverse Workloads with Cost Formula Analysis"**

### Primary Contributions

#### Contribution 1 — TPC-DS Evaluation
- Port Simpli-Squared's plan rewriting to work with TPC-DS schema
- Run all 99 TPC-DS queries on PostgreSQL with Simpli² vs native optimizer
- Compare execution time, cost estimates, query-by-query analysis
- Answer: Does Simpli² hold up beyond IMDB's specific characteristics?

#### Contribution 2 — Cost Formula Study
- Implement 5 variants of the indexed cost formula
- Run on both JOB (for reproducibility) and TPC-DS (new data)
- Identify which formula works best for which workload type
- Provide theoretical reasoning for the winning formula

#### Contribution 3 — Full Thread Scaling Analysis
- Run JOB and TPC-DS under Simpli² at 1, 2, 4, 6, 8, 10, 16, 20 threads
- Plot scaling curves for both Simpli² and PostgreSQL native
- Confirm or contradict the original paper's unverified claim

### Why This is Original

```
Can I find a published paper that:

  Tests Simpli-Squared on TPC-DS?              → NO ✗
  Tests Simpli-Squared on TPC-H?               → NO ✗
  Compares alternative cost formula variants?   → NO ✗
  Full thread scaling study (1-20 threads)?     → NO ✗
  Combines all three into one study?            → NO ✗

The research group that BUILT Simpli-Squared has not done this.
```

---

## 7. Implementation Plan

### 7.1 Technology Stack

| Component | Tool |
|-----------|------|
| Language | Python |
| Database | PostgreSQL 14+ |
| Benchmark 1 | JOB (IMDB) — already in repo |
| Benchmark 2 | TPC-DS |
| Baseline code | https://github.com/Asoke26/Simpli-Squared |
| Plotting | matplotlib / seaborn |
| Paper format | LaTeX (ACM 2-column) |

### 7.2 Setup Steps

```bash
# 1. Clone the Simpli-Squared repo
git clone https://github.com/Asoke26/Simpli-Squared
cd Simpli-Squared

# 2. Set up PostgreSQL (14+)
# Load IMDB dataset for JOB benchmark
# Follow repo instructions

# 3. Set up TPC-DS
# Download from: https://www.tpc.org/tpcds/
# Generate data (scale factor 1 = ~1GB)
# Load into PostgreSQL

# 4. Run baseline experiments
python simplycity-Simplified.py  # original JOB experiments

# 5. Extend to TPC-DS (our code)
python simpli2_tpcds.py          # new code we write
```

### 7.3 Experiment Design

#### Experiment 1: Reproduce Original Results
```
Dataset:    JOB (IMDB)
Database:   PostgreSQL
Metrics:    Total execution time, per-query time
Goal:       Match original paper's numbers ± 10%
```

#### Experiment 2: TPC-DS Evaluation (Primary Contribution)
```
Dataset:    TPC-DS (scale factor 1 and 10)
Database:   PostgreSQL
Queries:    All 99 TPC-DS queries
Comparison: Simpli² plan vs PostgreSQL native plan
Metrics:
  - Total execution time (sum of all 99 queries)
  - Per-query speedup/slowdown ratio
  - Number of queries where Simpli² wins vs loses
  - Cost estimate ratio (Simpli² cost / optimal cost)
```

#### Experiment 3: Cost Formula Comparison
```
Formulas tested:
  C1 = |FK| / 2^T       ← original
  C2 = |FK| / T
  C3 = |FK| / T²
  C4 = |FK| / e^T
  C5 = |FK| * (1/T)

For each formula:
  - Run on JOB (113 queries)
  - Run on TPC-DS (99 queries)
  - Record total execution time
  - Identify winning formula per workload
```

#### Experiment 4: Thread Scaling
```
Thread counts: 1, 2, 4, 6, 8, 10, 16, 20
Workloads:     JOB + TPC-DS
PostgreSQL setting: max_parallel_workers_per_gather = N
Metrics:
  - Execution time at each thread count
  - Speedup ratio vs 1-thread baseline
  - Point at which scaling flattens
```

### 7.4 Expected Graphs

```
Graph 1: Bar chart — JOB total time
  Bars: PostgreSQL native, Simpli² (reproduced), TrueCard
  Validates reproduction of original results

Graph 2: Bar chart — TPC-DS total time
  Bars: PostgreSQL native, Simpli² (ours)
  Primary contribution graph

Graph 3: Per-query scatter plot — TPC-DS
  X-axis: PostgreSQL native time per query
  Y-axis: Simpli² time per query
  Diagonal line = equal performance
  Points above line = Simpli² loses, below = Simpli² wins

Graph 4: Cost formula comparison
  X-axis: Formula variant (C1-C5)
  Y-axis: Total execution time
  Two series: JOB and TPC-DS

Graph 5: Thread scaling curves
  X-axis: Thread count (1-20)
  Y-axis: Execution time
  Two series: Simpli², PostgreSQL native
```

---

## 8. 8-Week Timeline

```
Week 1:
  - Read Simpli-Squared paper thoroughly
  - Set up PostgreSQL + IMDB dataset
  - Clone and run baseline repo
  - Understand the Python codebase

Week 2:
  - Reproduce original JOB results
  - Verify numbers match paper (±10%)
  - Set up TPC-DS dataset in PostgreSQL
  - Study TPC-DS schema structure

Week 3:
  - Analyze TPC-DS schema — identify FK/PK relationships
  - Adapt Simpli² plan rewriting code for TPC-DS schema
  - Run first TPC-DS experiments (partial)

Week 4:
  - Complete TPC-DS evaluation (all 99 queries)
  - Debug any query failures
  - Collect and record all raw timing data
  - Generate Graph 1 (reproduced JOB) and Graph 2 (TPC-DS)

Week 5:
  - Implement 5 cost formula variants in the Python code
  - Run formula comparison experiments on JOB + TPC-DS
  - Collect data, generate Graph 3 (scatter) and Graph 4 (formulas)

Week 6:
  - Run thread scaling experiments (1-20 threads)
  - Collect data, generate Graph 5 (scaling curves)
  - Start analysis: write down what results mean
  - Buffer week — catch up on anything delayed

Week 7:
  - Write paper in LaTeX (ACM 2-column format)
  - Sections: Abstract, Introduction, Background,
    Methodology, Experiments, Results, Discussion,
    Related Work, Conclusion

Week 8:
  - Finalize paper
  - Build presentation slides
  - Practice presentation
  - Submit draft paper
```

---

## 9. Work Division (5 Members)

| Member | Responsibility |
|--------|---------------|
| **Member 1** | Reproduce JOB baseline, PostgreSQL setup, verify original results |
| **Member 2** | TPC-DS dataset setup, schema analysis, FK/PK mapping |
| **Member 3** | Adapt Simpli² code for TPC-DS, run TPC-DS experiments |
| **Member 4** | Cost formula variants implementation, thread scaling experiments, all graphs |
| **Member 5** | Paper writing (LaTeX), presentation slides, journal entries |

> **Note:** All members should understand all parts. Division is for primary responsibility — cross-review is expected.

---

## 10. Hardware Utilization

| Hardware | How It's Used |
|----------|--------------|
| **Intel i7 14th gen (20 threads)** | Thread scaling experiments (1→20 threads) — directly relevant |
| **32GB DDR5 RAM** | TPC-DS scale factor 10 (~10GB) fits in memory for in-memory testing |
| **900GB Storage** | TPC-DS scale factor 100 (~100GB) for disk-based tests if needed |
| **RTX 4070Ti 16GB VRAM** | Not directly used — but GPU-accelerated PostgreSQL (pg_strom) could be an optional extension |

---

## 11. References

### Primary Paper
- Datta, A., Tsan, B., Izenov, Y., & Rusu, F. (2024). **Simpli-Squared: Optimizing Without Cardinality Estimates**. *Proceedings of the 2nd Workshop on Simplicity in Management of Data (SiMoD @ SIGMOD 2024)*. https://dl.acm.org/doi/10.1145/3663351.3663879

### Related Work from Same Group
- Datta, A. (2021). **Simpli-Squared: A Very Simple Yet Unexpectedly Powerful Join Ordering Algorithm Without Cardinality Estimates**. arXiv:2111.00163. https://arxiv.org/abs/2111.00163
- Datta, A., et al. (2023). **Analyzing Query Optimizer Performance in the Presence and Absence of Cardinality Estimates**. arXiv:2311.17293. https://arxiv.org/html/2311.17293
- Datta, A., et al. (2025). **PLANSIEVE: Real-time Suboptimal Query Plan Detection Through Incremental Refinements**. arXiv:2501.16544. https://arxiv.org/abs/2501.16544
- Datta, A. (2025). **Impact of Cardinality Estimation on Query Optimization** *(PhD Dissertation)*. UC Merced. https://escholarship.org/uc/item/8vm8z76v

### Benchmarks
- Leis, V., et al. (2015). **How Good Are Query Optimizers, Really?** *PVLDB*, 9(3), 204-215. https://www.vldb.org/pvldb/vol9/p204-leis.pdf
- TPC-DS Benchmark: https://www.tpc.org/tpcds/

### Related Research (Not Directly Competing)
- Zhao, J., et al. (2025). **Debunking the Myth of Join Ordering: Toward Robust SQL Analytics**. *SIGMOD 2025*. https://arxiv.org/html/2502.15181v1
- Leis, V. (2024). **Still Asking: How Good Are Query Optimizers, Really?** *PVLDB*. http://www.vldb.org/pvldb/vol18/p5531-viktor.pdf

### GitHub
- Simpli-Squared Repository: https://github.com/Asoke26/Simpli-Squared

---

## Submission Checklist

### Submission 1 — Project Proposal
- [ ] Problem statement (why CE is unreliable)
- [ ] Summary of base paper (Simpli-Squared)
- [ ] Identified gaps (TPC-DS, cost formula, thread scaling)
- [ ] Proposed contributions
- [ ] Timeline
- [ ] Hardware description

### Submission 2 — Presentation
- [ ] Paper explanation slides
- [ ] Preliminary TPC-DS results
- [ ] Methodology demo
- [ ] Live results if available

### Submission 3 — Draft Research Paper (ACM 2-column)
- [ ] Abstract
- [ ] Introduction
- [ ] Background (Bloom filters, LSM-trees, join ordering basics)
- [ ] Related Work
- [ ] Methodology
- [ ] Experimental Evaluation
- [ ] Results and Discussion
- [ ] Conclusion and Future Work
- [ ] References

### Bi-Weekly Journal Entries
- [ ] Week 2: Setup complete, baseline reproduced
- [ ] Week 4: TPC-DS experiments done
- [ ] Week 6: Formula + thread scaling done
- [ ] Week 8: Paper written, submission ready

---

*Last updated: 2026-02-27*
*Project directory: C:\Files\Study\8th Sem\DB Internals\Project*
