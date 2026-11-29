<div align="center">

# Extending CE-Free Query Optimization

Statistical, ML, and adaptive approaches that extend a cardinality-estimation-free query optimizer, with held-out and family-blind statistical validation.

![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL%2016-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![scikit-learn](https://img.shields.io/badge/scikit--learn-F7931E?style=flat-square&logo=scikitlearn&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-blue?style=flat-square)

</div>

## Overview

Built for the University of Moratuwa Database Internals module (group project, 2026), this work extends [Simpli-Squared](https://github.com/Asoke26/Simpli-Squared) (Datta et al., SiMoD @ SIGMOD 2024), a cardinality-estimation-free (CE-free) query optimizer. Simpli² performs well on OLTP workloads (JOB/IMDB, +26.5% vs PostgreSQL) but regresses on indexed JOB queries and TPC-DS star-schema queries. The project characterizes these failure modes and proposes rule-based, statistics-based, ML-based, and online-adaptive switchers that recover PostgreSQL parity or better, all validated with paired Wilcoxon tests, Holm correction, bootstrap confidence intervals, and family-blind splits.

> **Paper scope vs. repository scope.** The submitted workshop paper (`paper/main.tex`) covers **C1+C2+C3+C4** — the four contributions where methodology is statistically defensible. **C5/C6/C7/HALO** remain here as an *extended technical report* with banners marking known methodology caveats.

## Features

- **C1 — TPC-DS evaluation:** first TPC-DS test of Simpli²; the rewriter handles only 46/99 non-CTE queries (the rest are SQL parse/scope errors, not algorithmic failures).
- **C2 — Failure characterization:** three distinct failure modes (rewriter compatibility, index-blocked NL joins, star-schema mild regression) with significance testing.
- **C3 — Rule-based adaptive switcher:** 4 purely structural rules; avoids all 9 JOB-IX timeouts and all 50 TPC-DS rewriter failures; held-out rules transfer across benchmarks.
- **C4 — Selectivity-weighted sort key:** replaces `|FK|/2^T` using `pg_stats`; +22.3% on the TPC-DS rewritten subset, ≈0% on JOB.
- **C5+C6 — Logistic-regression switching with graph-topology features** (extended report; in-sample-tuned thresholds).
- **C7 — Thompson Sampling bandit** for online adaptation (extended report).
- **HALO — Hierarchical 4-layer optimizer** unifying all contributions (extended report).

## Tech Stack

| Layer | Technology |
|-------|------------|
| Database | PostgreSQL 16 (tuned for 64 GB RAM, `join_collapse_limit=1`) |
| Language | Python 3.11 |
| ML / stats | scikit-learn 1.4.2, scipy 1.13.1, pandas, numpy |
| Plotting | matplotlib, seaborn |
| Benchmarks | Join Order Benchmark (JOB/IMDB), TPC-DS |
| Reproducibility | Docker, Makefile, AWS EC2 (`g4dn.4xlarge`) |

## Getting Started

### Just want to see the results? (No setup needed)
Everything is pre-computed — open these in a browser:

| File | What you'll see |
|------|----------------|
| `docs/project_overview.html` | **Start here.** Interactive 8-tab report with charts |
| `results/benchmark_results.html` | Per-query JOB benchmark charts (NI and IX) |
| `results/significance.txt` | Paper-grade stats: Wilcoxon, Holm-corrected p-values, bootstrap 95% CIs |
| `results/c3_holdout.txt` | Held-out C3 cross-benchmark generalization |
| `results/c4_benchmark.txt` | Statistics-based C4 join ordering (22.3% improvement) |
| `results/SUMMARY.md` | 30-second overview of findings |

### Prerequisites (to re-run experiments)
- Python 3.11 (conda recommended), PostgreSQL 16
- Python deps pinned in `requirements.txt` (scikit-learn 1.4.2, scipy 1.13.1, etc.)
- Large datasets downloaded separately (IMDB ~4.8 GB, TPC-DS via dsdgen — see below)

### Installation
```bash
git clone https://github.com/patricnilackshan/ce-free-query-optimization.git
cd ce-free-query-optimization
conda create -n db-internals python=3.11 -y
conda activate db-internals
pip install -r requirements.txt
```

PostgreSQL setup (see `EC2_SETUP.md` for the full walkthrough):
```bash
sudo apt install -y postgresql-16
sudo systemctl start postgresql
sudo -u postgres createdb imdb
sudo -u postgres createdb tpcds
```
Connection settings are read from the standard PostgreSQL environment variables, defaulting to a local `postgres`/`postgres` setup:

| Variable | Default |
|----------|---------|
| `PGHOST` | `localhost` |
| `PGPORT` | `5432` |
| `PGUSER` | `postgres` |
| `PGPASSWORD` | `postgres` |

Set `from_collapse_limit = 1` and `join_collapse_limit = 1` in `postgresql.conf` (critical for reproducing results). A pinned Docker image (PostgreSQL 16 + Python 3.11) and a `Makefile` (`make help`, `make test`) are also provided.

### Datasets
```bash
# IMDB (JOB benchmark)
cd imdb/ && wget https://bonsai.cedardb.com/job/imdb.tgz && tar -xzf imdb.tgz
psql -U postgres -d imdb -f schema.sql
python load_imdb.py       # expect ~2,528,312 rows in title

# TPC-DS (generate with dsdgen from tpc.org, then load)
python tpcds/load_tpcds.py
```

## Usage

All commands assume the `DB Project/` directory and the `db-internals` conda env.

```bash
# Benchmarks (C1)
python experiments/run_benchmark.py nonindexed
python experiments/run_benchmark.py indexed          # after psql -f imdb/fkindexes.sql
python experiments/run_tpcds_benchmark.py nonindexed

# Analysis & simulation (C2, C3, C5, C6, C7 — no DB needed except C2)
python experiments/analyze_c2.py
python experiments/adaptive_c3.py
python experiments/classifier_c5.py
python experiments/bandit_c7.py
python experiments/halo.py

# C4 live benchmark (needs TPC-DS DB)
python tpcds/simpli2_tpcds_c4.py
python experiments/run_c4_benchmark.py
```

Scripts default to a `BASE` path (`/home/ubuntu/DB Project/`); update it at the top of each script when running elsewhere.

## Project Structure

```
ce-free-query-optimization/
├── README.md                  # this file
├── LICENSE                    # MIT license
├── Makefile                   # reproducibility entry points (make help)
├── Dockerfile                 # pinned PostgreSQL 16 + Python 3.11
├── requirements.txt           # pinned Python dependencies
├── EC2_SETUP.md               # AWS EC2 setup walkthrough
├── DB Internal Paper.pdf      # the original Simpli² paper
├── paper/                     # workshop paper source (C1+C2+C3+C4 scope)
├── docs/                      # interactive HTML reports
├── experiments/               # analysis & benchmark scripts (27 .py files)
├── results/                   # pre-computed outputs (CSV, TXT, JSON, HTML)
├── notes/                     # investigation notes (EXPLAIN dumps, anomalies)
├── imdb/                      # IMDB schema + loader (CSVs not included)
├── tpcds/                     # TPC-DS schema, queries, rewriter, indexes
└── Simpli-Squared/            # original paper's code (read-only)
```
Each subfolder has its own `README.md` with a detailed file index.

## Results / Findings

**Final numbers** (single-trial, all 4 scenarios, 300s timeout penalty):

| System | Total penalty | vs PostgreSQL |
|--------|--------------|---------------|
| Pure Simpli² | 24,513 s | −73% worse |
| Pure PostgreSQL | 14,182 s | baseline |
| **C3 rule-based** | **13,816 s** | **+2.6% (single-trial)** / −2.9% (multi-trial) |
| C4 (TPC-DS rewritten subset) | 105.7 s vs S²=136.1 s | +22.3% better |

Selected findings:
- **C1:** the headline "−10.5% TPC-DS regression" conflated SQL parse errors (charged 300s each) with true algorithmic regression; on the 46 rewriter-handled queries Simpli² runs at 0.87–0.94× geomean vs PG (`results/tpcds_corrected.txt`).
- **C3 generalizes:** rules derived on JOB and applied to TPC-DS leave a gap of ≈0% to PG; the reverse is 49% better than PG on held-out JOB (`results/c3_holdout.txt`).
- **R4 guardrail** (added after multi-trial failure analysis) brings multi-trial overall back to parity (13,701 s), validated by a family-based blind test: mean blind gain +128s ± 79s, t(19)=7.25, p<0.01, 19/20 splits positive (`results/c3_v2_blind_test.txt`).
- **C5** learned benchmark-specific patterns (cross-benchmark accuracy 40.1% vs 66.4% CV), confirming why the domain-knowledge C3 rules are more robust.

See `docs/project_overview.html` for the full interactive report, including the extended-report contributions (C5/C6/C7/HALO) with their methodology caveats.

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

## License

Distributed under the MIT License. See [`LICENSE`](LICENSE) for details. The `Simpli-Squared/` subdirectory contains the original authors' code and remains subject to its own license.

## Author

**Patric Nilackshan** — [GitHub](https://github.com/patricnilackshan) · [LinkedIn](https://linkedin.com/in/patricnilackshan)
