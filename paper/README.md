# `paper/` — Workshop Paper Source

| File | Description |
|------|-------------|
| `main.tex` | Paper source. Scope: C1+C2+C3+C4 (defensible). C5/C6/C7/HALO are excluded — see extended report in `docs/project_overview.html`. |
| `refs.bib` | 18-reference bibliography (Bao, Lero, Balsa, Neo, RTOS, SkinnerDB, Wilcoxon, Holm, Efron, etc.). |
| `gen_figures.py` | Regenerates all four figures from CSVs. Run: `python paper/gen_figures.py`. |
| `figures/` | Generated PDFs: `tpcds_scatter.pdf`, `job_fkfk_bar.pdf`, `tpcds_fkfk_bar.pdf`, `c3_overall.pdf`. |

## Building

LaTeX is not installed on the EC2 instance used for experiments. Build elsewhere:

```bash
cd paper
pdflatex main && bibtex main && pdflatex main && pdflatex main
```

The paper uses `acmart` (sigconf, nonacm). Get it from CTAN if your distro is old.

## Title

> **When Does CE-Free Query Optimization Fail?**
> *An Empirical Study, a Structural Router, and a Selectivity-Weighted Cost Model for Simpli²*

## Target venues

- DEEM 2026 (Workshop on Data Management for End-to-End ML, co-located with SIGMOD)
- aiDM 2026 (Workshop on AI-driven Data Management)
- SiMoD 2026 (the workshop where the original Simpli² paper appeared)
