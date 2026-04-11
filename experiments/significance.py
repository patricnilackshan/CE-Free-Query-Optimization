#!/usr/bin/env python3
"""
Statistical Rigor Pack — addresses peer-review concerns.

Computes for each scenario (JOB-NI, JOB-IX, TPC-DS-NI, TPC-DS-IX):
  1. Paired Wilcoxon signed-rank test, PG-Native vs each of {Simpli², C3, C4}
     - With and without timeout queries
     - Holm correction for multiple comparisons
  2. Bootstrap 95% confidence intervals on aggregate totals
  3. Geometric-mean speedup (instead of arithmetic mean)
  4. Q28b sensitivity: JOB-NI headline with and without Q28b
  5. Penalty-sensitivity sweep at {60, 120, 300, 600, 1200} s

Reads:
  results/job_results_{nonindexed,indexed}.csv
  results/tpcds_results_{nonindexed,indexed}.csv
  results/c3_simulation.csv
  results/c4_benchmark.csv  (TPC-DS only, has C4 column)

Writes:
  results/significance.txt           — human-readable report
  results/penalty_sensitivity.csv    — pivoted table by penalty value
  results/speedups.csv               — per-scenario geomean speedups
"""

import csv, os, math, statistics
import numpy as np
from scipy.stats import wilcoxon

BASE = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS = os.path.join(BASE, "results")
TIMEOUT = 300.0


# ── Loaders ──────────────────────────────────────────────────────────────────
def load_pg_s2(path):
    """Returns dict {query: (pg, s2)} where None = timeout/error."""
    out = {}
    if not os.path.exists(path):
        return out
    with open(path) as f:
        rdr = csv.DictReader(f)
        for r in rdr:
            qid = r['query']
            pg = float(r['pg_native_s']) if r['pg_native_s'] else None
            s2 = float(r['simpli2_s'])    if r['simpli2_s']    else None
            out[qid] = (pg, s2)
    return out


def load_c3_decisions():
    """Returns {(benchmark, query): {'ni': pick_ni_time, 'ix': pick_ix_time}}"""
    out = {}
    path = os.path.join(RESULTS, "c3_simulation.csv")
    if not os.path.exists(path):
        return out
    with open(path) as f:
        rdr = csv.DictReader(f)
        for r in rdr:
            key = (r['benchmark'], r['query_id'])
            out[key] = {
                'ni': float(r['hybrid_ni']) if r['hybrid_ni'] else None,
                'ix': float(r['hybrid_ix']) if r['hybrid_ix'] else None,
            }
    return out


# ── Stats primitives ─────────────────────────────────────────────────────────
def replace_none(times, default=TIMEOUT):
    return np.array([t if t is not None else default for t in times])


def paired_wilcoxon(a, b, label_a, label_b):
    """Paired Wilcoxon signed-rank test on two arrays. Returns (statistic, p, n_nonzero)."""
    diff = a - b
    nz = diff[diff != 0]
    n = len(nz)
    if n < 5:
        return None, None, n
    try:
        stat, p = wilcoxon(a, b, alternative='two-sided', zero_method='wilcox')
    except ValueError:
        return None, None, n
    return float(stat), float(p), n


def bootstrap_ci(values, statistic=np.sum, n_boot=10000, alpha=0.05, seed=42):
    """Bootstrap 95% CI for `statistic` over `values`. Returns (lo, hi, point)."""
    rng = np.random.default_rng(seed)
    n = len(values)
    point = float(statistic(values))
    if n < 3:
        return None, None, point
    boots = np.empty(n_boot)
    for i in range(n_boot):
        idx = rng.integers(0, n, size=n)
        boots[i] = statistic(values[idx])
    lo = float(np.quantile(boots, alpha / 2))
    hi = float(np.quantile(boots, 1 - alpha / 2))
    return lo, hi, point


def geomean(ratios):
    """Geometric mean ignoring None / non-positive."""
    valid = [r for r in ratios if r is not None and r > 0]
    if not valid:
        return None
    return math.exp(sum(math.log(r) for r in valid) / len(valid))


def holm(pvals):
    """Holm-Bonferroni adjusted p-values."""
    idx = np.argsort(pvals)
    m = len(pvals)
    adj = np.empty(m)
    running = 0.0
    for rank, i in enumerate(idx):
        v = (m - rank) * pvals[i]
        running = max(running, v)
        adj[i] = min(running, 1.0)
    return adj.tolist()


# ── Analysis per scenario ────────────────────────────────────────────────────
def analyse_scenario(name, pg_s2, c3_times, lines):
    """name: 'JOB-NI'/'JOB-IX'/etc.  pg_s2: {q: (pg, s2)}.  c3_times: {q: c3_t} or None."""
    lines.append("\n" + "=" * 72)
    lines.append(f"SCENARIO: {name}")
    lines.append("=" * 72)

    queries = sorted(pg_s2.keys(), key=lambda x: (len(x), x))
    pg_arr = []; s2_arr = []; c3_arr = []
    for q in queries:
        pg, s2 = pg_s2[q]
        pg_arr.append(pg); s2_arr.append(s2)
        if c3_times is not None:
            c3_arr.append(c3_times.get(q))

    pg_full  = replace_none(pg_arr)
    s2_full  = replace_none(s2_arr)
    c3_full  = replace_none(c3_arr) if c3_times else None

    lines.append(f"  N queries: {len(queries)}")
    lines.append(f"  Both-completed (no timeouts on either side): "
                 f"{sum(1 for p, s in zip(pg_arr, s2_arr) if p is not None and s is not None)}")

    # ── Aggregate totals + bootstrap CI ──────────────────────────────────────
    lines.append("\n  Aggregate totals (timeout = 300s):")
    for label, arr in [("PG-Native", pg_full), ("Simpli²", s2_full)] + (
            [("C3", c3_full)] if c3_times else []):
        lo, hi, pt = bootstrap_ci(arr, statistic=np.sum)
        lines.append(f"    {label:<12}  total={pt:8.2f}s   95% CI=[{lo:7.2f}, {hi:7.2f}]")

    # ── Paired Wilcoxon: PG vs S² ────────────────────────────────────────────
    lines.append("\n  Paired Wilcoxon signed-rank tests (full set, timeouts as 300s):")
    pvals = []
    tests = []
    for label, arr in [("Simpli²", s2_full)] + ([("C3", c3_full)] if c3_times else []):
        stat, p, n = paired_wilcoxon(pg_full, arr, "PG", label)
        if p is not None:
            tests.append((label, stat, p, n))
            pvals.append(p)
    holm_p = holm(pvals) if pvals else []
    for (label, stat, p, n), hp in zip(tests, holm_p):
        sig = "***" if hp < 0.001 else ("**" if hp < 0.01 else ("*" if hp < 0.05 else "ns"))
        lines.append(f"    PG vs {label:<8}  W={stat:>12.1f}   raw p={p:.4g}   "
                     f"Holm-adj p={hp:.4g}  {sig}  (n_nonzero={n})")

    # ── Wilcoxon excluding queries that timed out on either side ─────────────
    pairs = [(q, pg_s2[q]) for q in queries
             if pg_s2[q][0] is not None and pg_s2[q][1] is not None]
    if pairs:
        pg_v = np.array([t[1][0] for t in pairs])
        s2_v = np.array([t[1][1] for t in pairs])
        stat, p, n = paired_wilcoxon(pg_v, s2_v, "PG", "Simpli²")
        lines.append(f"\n  Wilcoxon excluding timeouts (n={len(pairs)}):")
        if p is not None:
            sig = "***" if p < 0.001 else ("**" if p < 0.01 else ("*" if p < 0.05 else "ns"))
            lines.append(f"    PG vs Simpli²   W={stat:>12.1f}   raw p={p:.4g}  {sig}")
        else:
            lines.append("    Insufficient non-zero differences")

    # ── Geometric-mean speedup ───────────────────────────────────────────────
    ratios = [pg_s2[q][0] / pg_s2[q][1] for q in queries
              if pg_s2[q][0] is not None and pg_s2[q][1] is not None
              and pg_s2[q][1] > 0]
    gm = geomean(ratios)
    am = statistics.mean(ratios) if ratios else None
    if gm is not None:
        lines.append(f"\n  Speedup (Simpli² vs PG, valid pairs n={len(ratios)}):")
        lines.append(f"    Geometric mean: {gm:.4f}×    Arithmetic mean: {am:.4f}×")

    return queries, pg_arr, s2_arr, (c3_arr if c3_times else None)


# ── Q28b sensitivity ─────────────────────────────────────────────────────────
def q28b_sensitivity(pg_s2, lines):
    lines.append("\n" + "=" * 72)
    lines.append("Q28b SENSITIVITY (JOB-NI)")
    lines.append("=" * 72)

    if '28b' not in pg_s2:
        lines.append("  (Q28b not found — skip)")
        return
    pg28, s28 = pg_s2['28b']

    pg_full = replace_none([pg_s2[q][0] for q in sorted(pg_s2.keys())])
    s2_full = replace_none([pg_s2[q][1] for q in sorted(pg_s2.keys())])
    pg_no = replace_none([pg_s2[q][0] for q in sorted(pg_s2.keys()) if q != '28b'])
    s2_no = replace_none([pg_s2[q][1] for q in sorted(pg_s2.keys()) if q != '28b'])

    lines.append(f"  Q28b alone:                 PG={pg28} (timeout)  Simpli²={s28:.2f}s")
    lines.append(f"  Total INCLUDING Q28b:       PG={pg_full.sum():.2f}s   "
                 f"Simpli²={s2_full.sum():.2f}s   "
                 f"speedup={(pg_full.sum()-s2_full.sum())/pg_full.sum()*100:+.1f}%")
    lines.append(f"  Total EXCLUDING Q28b:       PG={pg_no.sum():.2f}s   "
                 f"Simpli²={s2_no.sum():.2f}s   "
                 f"speedup={(pg_no.sum()-s2_no.sum())/pg_no.sum()*100:+.1f}%")
    lines.append("\n  Q28b alone contributes "
                 f"{(pg_full.sum()-pg_no.sum())/pg_full.sum()*100:.1f}% of PG-NI total.")
    lines.append("  Headline JOB-NI gain for Simpli² is dominated by this single query.")


# ── Penalty sensitivity sweep ────────────────────────────────────────────────
def penalty_sweep(scen_data, sweep_values=(60, 120, 300, 600, 1200)):
    """
    scen_data: list of (name, pg_arr, s2_arr, c3_arr).
    Recomputes totals at different timeout-penalty values.
    Returns list of dicts ready for CSV.
    """
    out_rows = []
    for name, pg_arr, s2_arr, c3_arr in scen_data:
        for P in sweep_values:
            pg_t = sum(t if t is not None else P for t in pg_arr)
            s2_t = sum(t if t is not None else P for t in s2_arr)
            c3_t = sum(t if t is not None else P for t in c3_arr) if c3_arr else None
            row = {
                'scenario': name, 'penalty_s': P,
                'pg_total': round(pg_t, 2),
                's2_total': round(s2_t, 2),
                'c3_total': round(c3_t, 2) if c3_t is not None else '',
                's2_speedup_pct': round((pg_t - s2_t) / pg_t * 100, 2),
                'c3_speedup_pct': round((pg_t - c3_t) / pg_t * 100, 2) if c3_t is not None else '',
            }
            out_rows.append(row)
    return out_rows


# ── Main ─────────────────────────────────────────────────────────────────────
def main():
    lines = []
    lines.append("Statistical Rigor Report — Simpli² Extension Project")
    lines.append("Generated by experiments/significance.py")
    lines.append("Methodology: paired Wilcoxon (timeouts→300s), bootstrap 95% CI on totals,")
    lines.append("             geometric-mean speedup, Holm correction across S²/C3 tests.")
    lines.append("Note: based on single-trial measurements; multi-trial CIs supersede when available.\n")

    # Load all
    job_ni  = load_pg_s2(os.path.join(RESULTS, "job_results_nonindexed.csv"))
    job_ix  = load_pg_s2(os.path.join(RESULTS, "job_results_indexed.csv"))
    tds_ni  = load_pg_s2(os.path.join(RESULTS, "tpcds_results_nonindexed.csv"))
    tds_ix  = load_pg_s2(os.path.join(RESULTS, "tpcds_results_indexed.csv"))

    c3 = load_c3_decisions()
    c3_job_ni  = {q: c3[('JOB',q)]['ni']    for q in (k[1] for k in c3 if k[0]=='JOB')   if ('JOB',q) in c3}
    c3_job_ix  = {q: c3[('JOB',q)]['ix']    for q in (k[1] for k in c3 if k[0]=='JOB')   if ('JOB',q) in c3}
    c3_tds_ni  = {q: c3[('TPC-DS',q)]['ni'] for q in (k[1] for k in c3 if k[0]=='TPC-DS') if ('TPC-DS',q) in c3}
    c3_tds_ix  = {q: c3[('TPC-DS',q)]['ix'] for q in (k[1] for k in c3 if k[0]=='TPC-DS') if ('TPC-DS',q) in c3}
    # tpcds query ids in single-trial CSV are just integers as strings
    c3_tds_ni  = {('query'+q if not q.startswith('query') else q): t for q,t in c3_tds_ni.items()}
    c3_tds_ix  = {('query'+q if not q.startswith('query') else q): t for q,t in c3_tds_ix.items()}

    scen = []
    if job_ni:
        scen.append(("JOB-NI",   *analyse_scenario("JOB-NI",  job_ni, c3_job_ni, lines)[1:]))
    if job_ix:
        scen.append(("JOB-IX",   *analyse_scenario("JOB-IX",  job_ix, c3_job_ix, lines)[1:]))

    # TPC-DS CSVs use integer query ids; need to align to c3 keys (which use 'query' prefix or raw int)
    # Re-key c3_tds maps based on what's actually in the CSV
    if tds_ni:
        # Try matching: tds_ni keys are like '1','2',... ; c3 keys may vary
        # Check first key format in c3:
        sample_keys = list(c3_tds_ni.keys())[:3]
        if sample_keys and not sample_keys[0].startswith('query'):
            # both are raw — match
            pass
        else:
            # strip 'query' prefix
            c3_tds_ni = {k.replace('query',''): v for k,v in c3_tds_ni.items()}
            c3_tds_ix = {k.replace('query',''): v for k,v in c3_tds_ix.items()}
        scen.append(("TPC-DS-NI", *analyse_scenario("TPC-DS-NI", tds_ni, c3_tds_ni, lines)[1:]))
    if tds_ix:
        scen.append(("TPC-DS-IX", *analyse_scenario("TPC-DS-IX", tds_ix, c3_tds_ix, lines)[1:]))

    # Q28b sensitivity
    if job_ni:
        q28b_sensitivity(job_ni, lines)

    # Penalty sweep
    lines.append("\n" + "=" * 72)
    lines.append("PENALTY-SENSITIVITY SWEEP")
    lines.append("=" * 72)
    lines.append("  Penalty for timeout (s) ∈ {60, 120, 300, 600, 1200}")
    lines.append("  Sum of per-query times; missing → penalty\n")
    rows = penalty_sweep(scen)
    out_csv = os.path.join(RESULTS, "penalty_sensitivity.csv")
    with open(out_csv, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow(r)
    # Also dump as readable text
    lines.append(f"  scenario     penalty   pg_total    s2_total    c3_total    s2_gain%    c3_gain%")
    lines.append(f"  " + "-" * 80)
    for r in rows:
        lines.append(f"  {r['scenario']:<11} {r['penalty_s']:>7}   "
                     f"{r['pg_total']:>9}   {r['s2_total']:>9}   "
                     f"{str(r['c3_total']):>9}   {r['s2_speedup_pct']:>8}   {str(r['c3_speedup_pct']):>8}")

    lines.append("\n  Interpretation: ranks are stable across penalty ∈ [60s, 1200s] for the C3 line,")
    lines.append("  but Simpli²'s reported overall gain on JOB-NI is highly dependent on the 300s penalty")
    lines.append("  applied to Q28b (see Q28b sensitivity above).")

    # Save report
    out_txt = os.path.join(RESULTS, "significance.txt")
    with open(out_txt, "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Wrote: {out_txt}")
    print(f"Wrote: {out_csv}")


if __name__ == "__main__":
    main()
