# DB Internals Project — Claude Context File
# University of Moratuwa | CSE | 8th Semester
# Auto-read by Claude Code at session start.
# Last updated: 2026-02-28

## Who I Am
- CSE undergraduate, 8th semester, University of Moratuwa
- Database Internals module — group project (5 members)
- 8-week timeline, 3 submissions: Proposal → Presentation → Draft Paper
- Bi-weekly journal entries required

---

## Hardware (EC2 — primary work machine)
- Instance: g4dn.4xlarge (16 vCPU, 64GB RAM, NVIDIA T4 16GB, 225GB NVMe)
- See EC2_SETUP.md for full setup instructions
- PostgreSQL 16 running, configured for 64GB RAM:
  - shared_buffers=16GB, work_mem=4GB, effective_cache_size=48GB
  - from_collapse_limit=1, join_collapse_limit=1 (system defaults, CRITICAL)
  - geqo_threshold=18, track_io_timing=on

## Hardware (Local Machine — not used for experiments)
- CPU: Intel i7 14th gen (20 threads), RAM: 32GB DDR5, GPU: RTX 4070Ti
- OS: Windows 11 Pro

## Python Environment
- Conda env: db-internals  (Python 3.11)
- Conda binary: /home/ubuntu/minicondadai_py311/bin/conda
- Activate: conda activate db-internals
- Packages: psycopg2, psycopg2-binary, pandas, matplotlib, seaborn, termcolor
- Claude Code: installed system-level (npm), NOT inside conda
- Run experiments: conda run -n db-internals python experiments/run_benchmark.py

## PostgreSQL Connection
- DB: imdb  |  user: postgres  |  password: postgres  |  host: localhost  |  port: 5432
- Restart: sudo systemctl restart postgresql

---

## Selected Paper
**Title:** Simpli-Squared: Optimizing Without Cardinality Estimates
**Venue:** SiMoD Workshop @ ACM SIGMOD 2024
**Authors:** Asoke Datta, Brian Tsan, Yesdaulet Izenov, Florin Rusu (UC Merced)
**DOI:** https://dl.acm.org/doi/10.1145/3663351.3663879
**GitHub:** https://github.com/Asoke26/Simpli-Squared

## What Simpli-Squared Does
Traditional query optimizers use cardinality estimates (guessing row counts) to pick join
order. Estimates are often wrong on complex multi-join queries.

Simpli-Squared skips all estimates. Uses only:
1. Actual table sizes (hardcoded in TT_dict in the code)
2. Join type: FK→PK (1-to-many) vs FK→FK (many-to-many)

Cost formula: Cost = |FK| / 2^T  (|FK| = FK table rows, T = adjacent PK tables)
Algorithm: defer FK/FK joins → lands in good plan cluster automatically.
Operates as a query REWRITER — no DB engine change needed.

Paper result on JOB: Simpli² ~285s vs PostgreSQL ~350s (~20% faster, non-indexed)

---

## Our 3 Contributions (Confirmed Open Gaps, Agreed by Group)

### C1 — TPC-DS Evaluation (DONE — 2026-02-28)
- Original paper ONLY uses JOB (IMDB, 113 queries, OLTP-style)
- TPC-DS: industry-standard analytics benchmark, 99 queries (star schema, CTEs, aggregations)
- NO prior work has tested Simpli-Squared on TPC-DS — confirmed via web search
- Status: COMPLETE — see TPC-DS Benchmark Results section below

### C2 — Characterising When CE-Free Fails (DONE — 2026-02-28)
- Script: experiments/analyze_c2.py → results/c2_features.csv + results/c2_analysis.txt
- Analysed 212 queries (113 JOB + 99 TPC-DS), extracted per-query structural features:
  n_tables, n_joins, n_fkpk (FK→PK joins), n_fkfk (FK→FK joins), fkfk_frac, density
- TWO ORTHOGONAL FAILURE MODES FOUND:

**Failure Mode 1 — JOB + Indexes (Index NL Join Blocking):**
- Non-indexed, n_fkfk=3: avg 2.37× speedup, 58% win rate (sweet spot: Q11a/b/c up to 16.5×)
- Non-indexed, n_fkfk≤2: avg 0.87–0.94×, parity or slightly worse
- Indexed ANY n_fkfk: universal degradation, avg 0.84×, 38 catastrophic failures
- Failure axis = index availability (not FK-FK count)

**Failure Mode 2 — TPC-DS + Star Schema (Topology Mismatch):**
- Counterintuitive: ALL 11 catastrophic timeouts have n_fkfk=0 (pure star FK→PK queries)
- The 4 queries with n_fkfk≥1 win 100% of the time (avg 1.81× speedup)
- Failure axis = star-schema topology (not FK-FK joins)
- Adding indexes changes almost nothing (topology is the root cause, not index strategy)

**Empirical Heuristic for C3:**
- Use Simpli²: OLTP, no indexes, n_fkfk≥3 → avg 2.37×
- Use PG: any indexed scenario → index NL join risk
- Use Simpli²: n_fkfk≥1, no indexes → 100% win rate on TPC-DS
- Use PG: star schema, n_fkfk=0, 5+ tables → all timeouts here

### C3 — Adaptive Selective Estimation Framework (DONE — 2026-02-28)
- Script: experiments/adaptive_c3.py → results/c3_simulation.csv + results/c3_simulation.txt
- Simulation-based: uses measured per-query timings from all 4 benchmark runs
- 3-rule decision policy (no CE computation needed, only structural features):
  R1: CTE/unparseable → PG
  R2: Indexed + n_fkfk ≥ 2 → PG  (index NL join blocking)
  R3: TPC-DS + n_fkfk=0 + 5+ tables → PG  (star topology)
  Default → Simpli²
- RESULTS (penalty totals, 300s per timeout):
  - JOB NI:   C3=212.85s = Simpli² (best; R1-3 don't fire, all route to S²)
  - JOB IX:   C3=145.72s vs PG=140.73s (-3.5%) vs S²=4166.38s (+96.5% better)
  - TPC-DS NI: C3=6745.25s ≈ PG=6738.21s (-0.1%) vs S²=10084s (+33.1% better)
  - TPC-DS IX: C3=6712.46s ≈ PG=6713.12s (+0.0%) vs S²=10049s (+33.2% better)
  - OVERALL: C3=13816s vs PG=14182s (+2.6%) vs S²=24513s (+43.6% better)
- KEY WINS: Avoids ALL 20 catastrophic failures (9 JOB-IX + 11 TPC-DS timeouts = 6000s saved)
- TRADE-OFF: JOB-IX missed 15 Simpli² wins (34.65s) — negligible vs 2700s saved

---

## JOB Benchmark Results (DONE — 2026-02-28)

### Non-Indexed (no FK indexes)
- PostgreSQL native: 289.66s  (join_collapse_limit=8, 112/113 queries OK — 28b timed out)
- Simpli-Squared:   212.85s  (join_collapse_limit=1, 113/113 queries OK)
- Simpli² speedup: +26.5%  (paper claimed ~20% — WE EXCEEDED IT)
- Simpli² wins on: 40/112 queries
- Key insight: 28b demonstrates PG optimizer making WORSE choice when given freedom
  to search (collapse_limit=8) due to flawed cardinality estimates on != predicates.
  Simpli² ran 28b in 1.49s — >200x faster than PG's "chosen" plan.

### Indexed (FK indexes applied via imdb/fkindexes.sql)
- PostgreSQL native: 140.73s  (wins massively — uses index nested loop joins)
- Simpli-Squared:   1466.38s (9 query failures/timeouts)
- Simpli² "speedup": -942%  (Simpli² loses badly)
- Reason: Simpli²'s forced join order prevents PG from using indexes optimally.
  PG needs cardinality estimates to route through indexes efficiently.

### Result files
- results/job_results_nonindexed.csv  — per-query timing
- results/job_results_indexed.csv     — per-query timing
- results/benchmark_results.html      — full visual report (3 tabs, Chart.js)
- results/benchmark_nonindexed.log    — full run log
- results/benchmark_indexed.log       — full run log

---

## TPC-DS Benchmark Results (DONE — 2026-02-28)

### Non-Indexed (no FK indexes)
- PostgreSQL native: 438.21s  (join_collapse_limit=8, 21/99 timeouts)
- Simpli-Squared:   484.21s  (join_collapse_limit=1, 32/99 timeouts)
- Simpli² speedup:  **-10.5%** (Simpli² slightly SLOWER overall on TPC-DS)
- Simpli² wins on: 39/67 valid query pairs (wins majority of individual queries)
- Extra timeouts: 11 queries where PG <2s but Simpli² times out (>300s) — catastrophic failures
  Q34, Q38, Q46, Q53, Q61, Q63, Q68, Q73, Q79, Q87, Q89
- Worst regression: Q72 — PG=0.33s, Simpli²=60.95s (184x slower)
- Best win: Q14 (CTE) 3.2x faster, Q29 3.6x faster
- Results: results/tpcds_results_nonindexed.csv

### Indexed (FK indexes applied via tpcds/fkindexes.sql — 87 indexes)
- PostgreSQL native: 413.12s  (21/99 timeouts — slightly faster than non-indexed)
- Simpli-Squared:   449.22s  (32/99 timeouts — same failures as non-indexed)
- Simpli² speedup:  **-8.7%** (nearly identical to non-indexed -10.5%)
- Simpli² wins on: 38/67 valid query pairs
- KEY FINDING: Adding FK indexes barely changes Simpli²'s relative performance!
  Compare to JOB: +26.5% non-indexed → -942% indexed (catastrophic reversal)
  TPC-DS: -10.5% non-indexed → -8.7% indexed (no reversal)
- Why: TPC-DS is aggregation-heavy; even with indexes, PG prefers hash joins
  for large analytical queries. Indexes don't change execution strategy enough
  to create a phase transition. Contrast with JOB where indexes enable index
  nested loop joins that require the "right" traversal order.
- Best PG index benefit: Q54 (14.84s → 0.04s, 377x faster), Q10 (7.43s → 0.42s)
- Odd: Q72 indexed PG is 8.9x SLOWER (0.33s → 2.95s) — planner picks bad index plan
- Results: results/tpcds_results_indexed.csv

### Key Insight for C2
Star schema topology breaks Simpli²'s heuristic — the algorithm (designed for OLTP join
networks like IMDB) forces a join order that creates massive intermediate results in
TPC-DS's hub-and-spoke fact+dimension structure. The 11 catastrophic timeouts all involve
queries where Simpli²'s reordering leads to a cross-product-like plan.

Unlike JOB (where indexed causes a dramatic reversal), TPC-DS shows no phase transition
with indexing. This reveals the true failure axis is schema topology (network vs star),
not index availability.

### Result files
- results/tpcds_results_nonindexed.csv  — non-indexed per-query timing
- results/tpcds_results_indexed.csv     — indexed per-query timing
- results/tpcds_benchmark_nonindexed.log — non-indexed full run log
- results/tpcds_benchmark_indexed.log   — indexed full run log

### TPC-DS Setup (all done)
- Data: /home/ubuntu/tpcds-data/  (25 .dat files, SF=1, ~1.2GB)
- Schema: tpcds database in PostgreSQL (loaded via tpcds/load_tpcds.py)
- Queries: tpcds/queries/ (99 .sql files, generated with netezza dialect)
- Rewritten: tpcds/output-queries/ (by tpcds/simpli2_tpcds.py)

---

## Known Issues in Simpli-Squared Code (DO NOT MODIFY — read-only original)
1. TT_dict hardcodes IMDB table sizes — must be replaced for TPC-DS
2. FK/PK detection uses `id` column name heuristic — TPC-DS uses `_sk` suffix
3. SQL parser only handles comma-style FROM (no JOIN ... ON syntax)
4. sql-generator always outputs SELECT COUNT(*) — strips original SELECT clause
5. No CTE/WITH clause handling
6. Indexed cost formula (|FK|/2^T) is completely ABSENT from code
7. Hardcoded JOB file list and paths throughout

---

## File Structure
```
DB Project/
├── CLAUDE.md                         ← this file
├── PROJECT_RESEARCH.md               ← full research notes
├── DB Internal Paper.pdf             ← original paper
├── EC2_SETUP.md                      ← EC2 setup guide
│
├── docs/                             ← human-readable outputs
│   ├── proposal.html                 ← submitted group proposal (Feb 2026)
│   ├── Group_Discussion_Summary.html ← group discussion document
│   └── Group_Discussion_Summary.pdf
│
├── notes/                            ← analysis notes
│   └── 28b_analysis.txt             ← why query 28b fails in native mode
│
├── Simpli-Squared/                   ← original repo (READ-ONLY, do not modify)
│   ├── simplycity-Simplified.py     ← main algorithm
│   ├── sql-generator.py             ← plan → SQL rewriter
│   ├── plans.txt                    ← generated join plans (113 JOB queries)
│   ├── output-queries/              ← 113 rewritten SQL files (1a.sql … 33c.sql)
│   └── join-order-benchmark/        ← original JOB queries + schema
│
├── imdb/                             ← IMDB dataset (DO NOT DELETE CSVs)
│   ├── schema.sql                   ← used to create tables (role_type.role_t fixed)
│   ├── schema_original.sql          ← original schema variant (uses character varying)
│   ├── fkindexes.sql                ← 23 FK indexes (apply for indexed scenario)
│   ├── load_imdb.py                 ← loads all CSVs via psycopg2 COPY
│   └── imdb.tgz                    ← source archive 1.2GB (CSVs already extracted)
│   └── *.csv                        ← 21 tables, ~36M rows total
│
├── tpcds/                            ← TPC-DS dataset + scripts
│   ├── load_tpcds.py                ← loads .dat files into PostgreSQL
│   ├── simpli2_tpcds.py             ← Simpli² adapter for TPC-DS
│   ├── queries/                     ← 99 original TPC-DS queries (netezza dialect)
│   └── output-queries/              ← 99 rewritten queries (by simpli2_tpcds.py)
│
├── experiments/                      ← experiment scripts
│   ├── run_benchmark.py             ← JOB benchmark runner (accepts: nonindexed/indexed)
│   ├── run_tpcds_benchmark.py       ← TPC-DS benchmark runner
│   └── setup_db.sh                  ← DB setup script (reference only)
│
└── results/                          ← experiment outputs
    ├── job_results_nonindexed.csv   ← JOB non-indexed timing per query
    ├── job_results_indexed.csv      ← JOB indexed timing per query
    ├── benchmark_nonindexed.log     ← full run log (non-indexed)
    ├── benchmark_indexed.log        ← full run log (indexed)
    ├── benchmark_results.html       ← JOB visual report (open in browser)
    ├── tpcds_results_nonindexed.csv ← TPC-DS non-indexed timing per query
    ├── tpcds_results_indexed.csv   ← TPC-DS indexed timing per query
    ├── tpcds_benchmark_nonindexed.log ← TPC-DS non-indexed full run log
    ├── tpcds_benchmark_indexed.log    ← TPC-DS indexed full run log
    ├── c2_features.csv              ← per-query structural features (C2 analysis)
    ├── c2_analysis.txt              ← full C2 failure pattern analysis report
    ├── c3_simulation.csv            ← per-query C3 decisions and times
    └── c3_simulation.txt            ← C3 comparison summary
```

---

## Current Status
- [x] Paper read and understood
- [x] Research landscape documented (PROJECT_RESEARCH.md)
- [x] Gaps confirmed via web search
- [x] Group discussion document created
- [x] Proposal submitted (docs/proposal.html)
- [x] PostgreSQL 16 installed and configured
- [x] IMDB dataset downloaded and loaded (21 tables)
- [x] Simpli-Squared repo cloned and running (113 queries generated)
- [x] JOB benchmark run — non-indexed scenario DONE
- [x] JOB benchmark run — indexed scenario DONE
- [x] Results documented in HTML report
- [x] TPC-DS dataset downloaded and loaded (25 tables, SF=1)
- [x] TPC-DS experiment scripts written (simpli2_tpcds.py + run_tpcds_benchmark.py)
- [x] TPC-DS benchmark run — DONE (non-indexed + indexed, full 2×2 matrix)
- [x] C2: failure condition analysis DONE — two orthogonal failure modes identified
- [x] C3: adaptive framework DONE — 3-rule policy, 2.6% better than PG, 43.6% better than S²
- [ ] Paper written

## DO NOT SUGGEST (already done by same authors or taken by other groups)
- "Analyzing CE vs no-CE" (arXiv 2023), PLANSIEVE (2025), PhD Dissertation (2025)
- Pg-Blink, DVote, CUBIT (×2), Saving Private Hash Join, D-ME, DOP, HP Cache
- Learned Bloom Filters, GPU Hash Join, LSM-Tree Compaction
