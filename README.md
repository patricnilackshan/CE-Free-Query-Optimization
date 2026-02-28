# Extending CE-Free Query Optimization: TPC-DS, Failure Analysis, and Adaptive Switching

**University of Moratuwa — Database Internals Module (Group Project, 2026)**

This repository extends [Simpli-Squared](https://github.com/Asoke26/Simpli-Squared)
(Datta et al., SiMoD @ SIGMOD 2024), a cardinality-estimation-free query optimizer,
along three dimensions:

| Contribution | Summary | Result |
|---|---|---|
| **C1 — TPC-DS Evaluation** | First evaluation of Simpli² on TPC-DS (99 queries, star schema, non-indexed and indexed) | Simpli² regresses −10.5% / −8.7%; 11 extra timeouts |
| **C2 — Failure Characterization** | Per-query structural analysis identifies two orthogonal failure modes | Index-blocked NL joins (JOB) vs star-topology mismatch (TPC-DS) |
| **C3 — Adaptive Policy** | 3-rule switching policy selects PG or Simpli² per query | +2.6% vs pure PG, +43.6% vs pure Simpli² across all 4 scenarios |

---

## Table of Contents

1. [Repository Structure](#repository-structure)
2. [Requirements](#requirements)
3. [Python Environment](#python-environment)
4. [PostgreSQL Setup](#postgresql-setup)
5. [IMDB Dataset (for JOB)](#imdb-dataset-for-job)
6. [TPC-DS Dataset](#tpc-ds-dataset)
7. [JOB Benchmarks (C1-JOB)](#job-benchmarks-c1-job)
8. [TPC-DS Benchmarks (C1-tpcds)](#tpc-ds-benchmarks-c1-tpcds)
9. [C2 — Failure Analysis](#c2--failure-analysis)
10. [C3 — Adaptive Simulation](#c3--adaptive-simulation)
11. [Generate Paper Figures](#generate-paper-figures)
12. [Results Summary](#results-summary)
13. [Path Configuration](#path-configuration)
14. [Viewing the Report](#viewing-the-report)

---

## Repository Structure

```
DB Project/
│
├── README.md
├── .gitignore
│
├── Simpli-Squared/                    ← original repo (READ-ONLY — do not modify)
│   ├── simplycity-Simplified.py      ← core JOB algorithm
│   ├── sql-generator.py              ← plan → SQL rewriter
│   ├── plans.txt                     ← generated join plans (113 JOB queries)
│   └── output-queries/               ← 113 rewritten JOB SQL files
│
├── imdb/                              ← IMDB schema & loader (CSVs excluded — see setup)
│   ├── schema.sql                    ← CREATE TABLE statements
│   ├── fkindexes.sql                 ← 23 FK indexes (indexed scenario)
│   └── load_imdb.py                  ← loads CSVs into PostgreSQL
│
├── tpcds/                             ← TPC-DS setup
│   ├── simpli2_tpcds.py              ← Simpli² adapter for TPC-DS
│   ├── load_tpcds.py                 ← loads .dat files into PostgreSQL
│   ├── fkindexes.sql                 ← 87 FK indexes (indexed scenario)
│   ├── queries/                      ← 99 original TPC-DS SQL queries
│   └── output-queries/               ← rewritten queries (auto-generated)
│
├── experiments/
│   ├── run_benchmark.py              ← JOB benchmark runner
│   ├── run_tpcds_benchmark.py        ← TPC-DS benchmark runner
│   ├── analyze_c2.py                 ← C2 failure condition analysis
│   └── adaptive_c3.py               ← C3 adaptive policy simulation
│
├── results/                           ← pre-computed outputs (committed)
│   ├── job_results_nonindexed.csv
│   ├── job_results_indexed.csv
│   ├── tpcds_results_nonindexed.csv
│   ├── tpcds_results_indexed.csv
│   ├── c2_features.csv
│   ├── c2_analysis.txt
│   ├── c3_simulation.csv
│   ├── c3_simulation.txt
│   └── benchmark_results.html        ← interactive report (7 tabs, open in browser)
│
└── paper/
    ├── main.tex                       ← LaTeX paper
    ├── refs.bib
    ├── gen_figures.py                 ← generates PDF figures from results CSVs
    └── figures/                       ← generated PDF figures
```

---

## Requirements

**Our hardware (EC2 g4dn.4xlarge):**
- 16 vCPU, 64 GB RAM, 225 GB NVMe SSD, Ubuntu 22.04

**Minimum recommended:**
- 16 GB RAM (32 GB+ preferred for TPC-DS)
- 100 GB free disk (IMDB ~10 GB extracted; TPC-DS SF1 ~3 GB)
- PostgreSQL 14+
- Python 3.9+, Miniconda or Anaconda

---

## Python Environment

```bash
# Create the conda environment
conda create -n db-internals python=3.11 -y
conda activate db-internals

# Install dependencies
pip install psycopg2-binary pandas matplotlib seaborn termcolor
```

All experiment commands use `conda run -n db-internals python ...`.

---

## PostgreSQL Setup

```bash
# Install PostgreSQL 16
sudo apt install -y postgresql-16
sudo systemctl start postgresql
sudo systemctl enable postgresql

# Set password
sudo -u postgres psql -c "ALTER USER postgres PASSWORD 'postgres';"

# Create databases
sudo -u postgres createdb imdb
sudo -u postgres createdb tpcds
```

**Configure PostgreSQL** — find your config file with
`sudo -u postgres psql -c "SHOW config_file;"` then edit it:

```ini
# Memory — tune to ~25% RAM for shared_buffers
shared_buffers          = 16GB     # 4GB on 16 GB machine
work_mem                = 4GB      # 1GB on 16 GB machine
effective_cache_size    = 48GB     # 12GB on 16 GB machine

# Critical — benchmark scripts override join_collapse_limit per-run,
# but the system default must be 1
from_collapse_limit     = 1
join_collapse_limit     = 1

# Diagnostics
track_io_timing         = on
geqo_threshold          = 18
```

```bash
sudo systemctl restart postgresql
```

---

## IMDB Dataset (for JOB)

The IMDB CSV files (~10 GB extracted) are **not included** in this repo.

```bash
# Step 1 — Download (from CWI / Leis et al. JOB dataset)
cd imdb/
wget https://bonsai.cedardb.com/job/imdb.tgz

# Step 2 — Extract
tar -xzf imdb.tgz
cd ..

# Step 3 — Create schema
psql -U postgres -d imdb -f imdb/schema.sql

# Step 4 — Load CSVs (~10–15 min for 36 M rows)
conda run -n db-internals python imdb/load_imdb.py
```

> **Note:** The `role_type` table has its column renamed from `role` to `role_t`
> in `imdb/schema.sql` already. If you load from a different source you may
> need: `ALTER TABLE role_type RENAME COLUMN role TO role_t;`

**Verify:**
```bash
psql -U postgres -d imdb -c "SELECT COUNT(*) FROM title;"
# Expected: ~2,528,312 rows
```

---

## TPC-DS Dataset

TPC-DS data is generated with **dsdgen** (the official TPC data generator).
The `.dat` files are **not included** in this repo.

### Step 1 — Download and compile dsdgen

The TPC-DS toolkit requires accepting TPC's license agreement.

1. Visit **tpc.org** → TPC-DS → Download Tools
2. Extract the archive, then compile:
   ```bash
   cd DSGen-software-code-3.2.0rc1/tools
   make
   ```

### Step 2 — Generate data at Scale Factor 1

```bash
mkdir -p ~/tpcds-data

# Generates ~3 GB of .dat files (SF1)
./dsdgen -SCALE 1 -DIR ~/tpcds-data -TERMINATE N
```

### Step 3 — Create schema and load data

The TPC-DS DDL is in the toolkit at `tools/tpcds.sql`:
```bash
psql -U postgres -d tpcds -f /path/to/DSGen-software-code-3.2.0rc1/tools/tpcds.sql
```

Then load:
```bash
# If your data is not at ~/tpcds-data, update TPCDS_DIR in tpcds/load_tpcds.py first
conda run -n db-internals python tpcds/load_tpcds.py
# Takes ~5 min at SF1
```

**Verify:**
```bash
psql -U postgres -d tpcds -c "SELECT COUNT(*) FROM store_sales;"
# Expected: ~2,880,404 rows
```

### Step 4 — Generate Simpli² rewritten queries

```bash
conda run -n db-internals python tpcds/simpli2_tpcds.py
# Writes rewritten SQL to tpcds/output-queries/
# CTE queries (28 of 99) are copied as-is — Simpli² cannot rewrite CTEs
```

---

## JOB Benchmarks (C1-JOB)

Run inside **tmux** for long jobs: `tmux new -s bench`, detach with `Ctrl+B D`.

### Non-indexed

```bash
conda run -n db-internals python experiments/run_benchmark.py nonindexed
```

- Output: `results/job_results_nonindexed.csv`, `results/benchmark_nonindexed.log`
- Runtime: ~10–15 min
- Our result: PG = 289.66 s → Simpli² = 212.85 s (**+26.5%**)

### Indexed

Apply FK indexes first, then run:

```bash
psql -U postgres -d imdb -f imdb/fkindexes.sql

conda run -n db-internals python experiments/run_benchmark.py indexed
```

- Output: `results/job_results_indexed.csv`, `results/benchmark_indexed.log`
- Runtime: ~5–10 min (PG is fast with indexes)
- Our result: PG = 140.73 s → Simpli² = 1,466.38 s (**PG wins 10×**)

**To drop FK indexes** before re-running non-indexed:
```bash
psql -U postgres -d imdb -c "
  SELECT 'DROP INDEX IF EXISTS ' || indexname || ';'
  FROM pg_indexes WHERE schemaname='public' AND indexname LIKE 'fk_%'
" -t -A | psql -U postgres -d imdb
```

---

## TPC-DS Benchmarks (C1-TPC-DS)

### Non-indexed

```bash
conda run -n db-internals python experiments/run_tpcds_benchmark.py nonindexed
```

- Output: `results/tpcds_results_nonindexed.csv`, `results/tpcds_benchmark_nonindexed.log`
- Runtime: **30–90 min** (21 PG queries and 32 S² queries hit the 300 s timeout)
- Our result: PG = 438.21 s raw → Simpli² = 484.21 s raw (**S² loses −10.5%**)

### Indexed

```bash
# Index creation takes ~5–10 min (87 indexes across 3 large fact tables)
psql -U postgres -d tpcds -f tpcds/fkindexes.sql

conda run -n db-internals python experiments/run_tpcds_benchmark.py indexed
```

- Output: `results/tpcds_results_indexed.csv`, `results/tpcds_benchmark_indexed.log`
- Our result: PG = 413.12 s → Simpli² = 449.22 s (**S² loses −8.7%**)

---

## C2 — Failure Analysis

Requires all four benchmark result CSVs **and** live database connections
to `imdb` and `tpcds` (reads PK metadata from `information_schema`).

```bash
conda run -n db-internals python experiments/analyze_c2.py
```

- Output: `results/c2_features.csv`, `results/c2_analysis.txt`
- Runtime: ~1 min

**What it produces:**
- Per-query structural features: `n_tables`, `n_joins`, `n_fkpk`, `n_fkfk`, `density`
- Grouped speedup/win-rate/timeout statistics by `n_fkfk`
- Identifies two orthogonal failure modes:
  1. **JOB + indexed, `n_fkfk ≥ 2`** → index NL join blocking (avg 0.41× speedup, all 9 timeouts)
  2. **TPC-DS, `n_fkfk = 0`, `n_tables ≥ 5`** → star-topology misidentification (all 11 extra timeouts)
- Key positive finding: TPC-DS queries with `n_fkfk ≥ 1` achieve **100% win rate, 0 timeouts**

---

## C3 — Adaptive Simulation

Requires `results/c2_features.csv` and all four benchmark CSVs.
**No database connection needed** — pure post-hoc simulation.

```bash
conda run -n db-internals python experiments/adaptive_c3.py
```

- Output: `results/c3_simulation.csv`, `results/c3_simulation.txt`
- Runtime: seconds (no queries executed)

**Decision rules (applied in order):**

| Rule | Condition | Route to |
|------|-----------|----------|
| R1 | CTE query or SQL unparseable | PostgreSQL |
| R2 | Indexed scenario AND `n_fkfk ≥ 2` | PostgreSQL |
| R3 | TPC-DS AND `n_fkfk = 0` AND `n_tables ≥ 5` | PostgreSQL |
| Default | — | Simpli² |

> **Simulation note:** For each query the script selects the already-measured
> PG or Simpli² time based on the rule above. This is equivalent to a real
> adaptive router because all queries execute independently on a static dataset.
> If the chosen mode timed out, the script falls back to the other mode's time.

**Our results (penalty-adjusted totals, 300 s per timeout):**

| Scenario | Pure PG | Pure S² | C3 Hybrid | vs PG | vs S² |
|----------|---------|---------|-----------|-------|-------|
| JOB NI | 589.66 s | 212.85 s | **212.85 s** | +63.9% | ±0% |
| JOB IX | 140.73 s | 4,166.38 s | **145.72 s** | −3.5% | +96.5% |
| TPC-DS NI | 6,738.21 s | 10,084.21 s | **6,745.25 s** | −0.1% | +33.1% |
| TPC-DS IX | 6,713.12 s | 10,049.22 s | **6,712.46 s** | ±0% | +33.2% |
| **All** | **14,181.72 s** | **24,512.65 s** | **13,816.28 s** | **+2.6%** | **+43.6%** |

---

## Generate Paper Figures

Requires `results/*.csv` (pre-computed, already in the repo).

```bash
conda run -n db-internals python paper/gen_figures.py
# Writes 4 PDF figures to paper/figures/
```

| Figure file | Content |
|-------------|---------|
| `tpcds_scatter.pdf` | Per-query PG/S² ratio for TPC-DS (NI and IX) |
| `job_fkfk_bar.pdf` | JOB average speedup grouped by FK–FK join count |
| `tpcds_fkfk_bar.pdf` | TPC-DS speedup and timeout count by FK–FK count |
| `c3_overall.pdf` | C3 vs PG vs Simpli² across all four scenarios |

**To compile the paper in Overleaf:**
1. Upload `paper/main.tex` and `paper/refs.bib`
2. Create a `figures/` folder and upload all four PDFs
3. Compiler: **pdfLaTeX**

---

## Results Summary

Pre-computed results are committed to `results/`. You can inspect them without
re-running any benchmarks.

Open `results/benchmark_results.html` in a browser for the full interactive
report (7 tabs: JOB NI · JOB IX · TPC-DS NI · TPC-DS IX · Summary · C2 · C3).

---

## Path Configuration

Several scripts contain hardcoded paths matching our EC2 setup.
Before running on a different machine, update these:

| Script | Line(s) to update | Default value |
|--------|-------------------|---------------|
| `imdb/load_imdb.py` | `IMDB_DIR` | `/home/ubuntu/DB Project/imdb` |
| `tpcds/load_tpcds.py` | `TPCDS_DIR` | `/home/ubuntu/tpcds-data` |
| `tpcds/simpli2_tpcds.py` | `QUERY_DIR`, `OUTPUT_DIR` | `/home/ubuntu/DB Project/tpcds/...` |
| `experiments/run_benchmark.py` | `JOB_QUERY_DIR`, `SIMPLI2_QUERY_DIR`, `RESULTS_DIR` | `/home/ubuntu/DB Project/...` |
| `experiments/run_tpcds_benchmark.py` | `QUERY_DIR`, `SIMPLI2_QUERY_DIR`, `RESULTS_DIR` | `/home/ubuntu/DB Project/...` |
| `experiments/analyze_c2.py` | `RESULTS_DIR`, `JOB_QUERY_DIR`, `TPCDS_QUERY_DIR` | `/home/ubuntu/DB Project/...` |
| `experiments/adaptive_c3.py` | `RESULTS_DIR` | `/home/ubuntu/DB Project/results` |

---

## Known Issues

| Symptom | Fix |
|---------|-----|
| `column "role" does not exist` on IMDB load | Run `ALTER TABLE role_type RENAME COLUMN role TO role_t;` |
| Query 28b times out in JOB native mode | Expected finding — PG's CE fails on `!=` predicates; Simpli² solves it in 1.49 s |
| Simpli² much slower in JOB indexed mode | Expected — forced join order blocks index nested-loop joins |
| `psql: Peer authentication failed` | Use full DSN: `psql -U postgres -h localhost -d imdb` |
| TPC-DS load skips tables | Check that `TPCDS_DIR` points to the directory containing `.dat` files |

---

## GitHub Setup Note

The `Simpli-Squared/` directory is itself a git repository (cloned from
[Asoke26/Simpli-Squared](https://github.com/Asoke26/Simpli-Squared)).
When you push this project to GitHub, git will treat it as an
**unregistered submodule** and the folder will appear empty to others.

**To fix this before your first push:**
```bash
# Option A — Use a proper git submodule (recommended)
git rm -r --cached Simpli-Squared
git submodule add https://github.com/Asoke26/Simpli-Squared Simpli-Squared
git commit -m "Add Simpli-Squared as git submodule"

# Cloners will then run:
git clone --recurse-submodules <your-repo-url>
```

```bash
# Option B — Flatten into regular files (simpler but loses upstream link)
rm -rf Simpli-Squared/.git
git add Simpli-Squared/
git commit -m "Include Simpli-Squared as regular files"
```

---

## Citation

Please also cite the original paper this work extends:

```bibtex
@inproceedings{datta2024simplisquared,
  author    = {Datta, Asoke and Tsan, Brian and Izenov, Yesdaulet and Rusu, Florin},
  title     = {Simpli-Squared: Optimizing Without Cardinality Estimates},
  booktitle = {Workshop on Simplicity in Management of Data (SiMoD @ SIGMOD)},
  year      = {2024},
  doi       = {10.1145/3663351.3663879}
}
```
