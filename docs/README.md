# `docs/` — Interactive Reports

Two HTML files, no setup needed — open in any browser.

| File | What it is | When to read |
|------|------------|--------------|
| **`project_overview.html`** | Main interactive 8-tab report covering all contributions. Charts, tables, methodology callouts, and findings. | Start here. |
| `dataset_explainer.html` | Visual primer on the JOB and TPC-DS schemas (tables, joins, query examples). | If you want background on the benchmarks before reading the main report. |

## Navigation in `project_overview.html`

The top nav has 8 tabs. Tabs marked with **⚠** (orange) are *extended technical report* — not in the workshop paper. Each extended tab has a banner explaining its known methodology limitation.

| Tab | Scope | Note |
|-----|-------|------|
| Overview | — | Front page with summary numbers and quick navigation |
| C1 & C2 — Discovery | **paper** | TPC-DS evaluation + failure characterization |
| C3 — Rule-Based | **paper** | The 3-rule adaptive policy + held-out generalization test |
| C4 — Statistics | **paper** | Selectivity-weighted sort key (workload-dependent) |
| ⚠ C5 & C6 — ML | extended | Logistic regression + graph topology features (caveats: in-sample tuning, 40.1% cross-benchmark accuracy) |
| ⚠ C7 — Bandit | extended | Thompson Sampling (caveat: closed-loop sim with informed priors) |
| ⚠ HALO — Unified | extended | 4-layer framework (caveat: oracle-leakage in L3, ±60s variance) |
| Final Results | — | Summary tables + comparison charts |

## Removed

The previous `proposal.html`, `Group_Discussion_Summary.html`, and `proposal_moodle.txt` were stale Feb 2026 internal documents from project planning, with claims that were later corrected (e.g., "S² is 10× slower indexed" — the multi-trial story is more nuanced; "3 contributions" — we have 4 paper contributions plus extended report). They are removed; the corrected material is in the report and paper.
