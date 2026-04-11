#!/usr/bin/env python3
"""
Statistical Rigor Pack — multi-trial variant.

Reads from results/{db}_results_{scen}_unified.csv (per-query median where
multi-trial succeeded, single-trial otherwise) and recomputes:
  - Paired Wilcoxon signed-rank (PG vs S² and PG vs C3) per scenario
  - Bootstrap 95% CIs on aggregate totals
  - Geometric-mean speedups
  - Q28b sensitivity (with/without)
  - Penalty-sensitivity sweep at {60, 120, 300, 600, 1200} s

Outputs:
  results/significance_multitrial.txt
  results/penalty_sensitivity_multitrial.csv
"""

import csv, os, math, statistics
import numpy as np
from scipy.stats import wilcoxon

BASE = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS = os.path.join(BASE, "results")
TIMEOUT = 300.0


def load_unified(path):
    """Returns dict {qid: (pg, s2)} where None = failure (will be timeout-penalised)."""
    out = {}
    if not os.path.exists(path):
        return out
    rows = {}
    with open(path) as f:
        rdr = csv.DictReader(f)
        for r in rdr:
            qid = r['query']
            mode = r['mode']
            try:
                v = float(r['value']) if r['value'] else None
            except ValueError:
                v = None
            rows.setdefault(qid, {})[mode] = v
    for qid, m in rows.items():
        out[qid] = (m.get('PG-Native'), m.get('Simpli2'))
    return out


def load_c3_decisions():
    """C3 decisions are computed in adaptive_c3 and stored in c3_simulation.csv."""
    path = os.path.join(RESULTS, "c3_simulation.csv")
    if not os.path.exists(path):
        return {}
    out = {}
    with open(path) as f:
        rdr = csv.DictReader(f)
        for r in rdr:
            key = (r['benchmark'], r['query_id'])
            out[key] = {
                'd_ni': r['decision_ni'], 'd_ix': r['decision_ix'],
            }
    return out


def replace_none(times, default=TIMEOUT):
    return np.array([t if t is not None else default for t in times])


def paired_wilcoxon(a, b):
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


def bootstrap_ci(values, n_boot=10000, alpha=0.05, seed=42):
    rng = np.random.default_rng(seed)
    n = len(values)
    point = float(values.sum())
    if n < 3:
        return None, None, point
    boots = np.empty(n_boot)
    for i in range(n_boot):
        boots[i] = values[rng.integers(0, n, size=n)].sum()
    return float(np.quantile(boots, alpha / 2)), float(np.quantile(boots, 1 - alpha / 2)), point


def geomean(ratios):
    valid = [r for r in ratios if r is not None and r > 0]
    if not valid:
        return None
    return math.exp(sum(math.log(r) for r in valid) / len(valid))


def holm(pvals):
    if not pvals:
        return []
    idx = np.argsort(pvals)
    m = len(pvals)
    adj = np.empty(m)
    running = 0.0
    for rank, i in enumerate(idx):
        v = (m - rank) * pvals[i]
        running = max(running, v)
        adj[i] = min(running, 1.0)
    return adj.tolist()


def derive_c3(qid, pg, s2, has_cte, n_fkfk, n_tables, scenario, is_tpcds):
    """Apply C3 rules to decide which timing to use. Mirrors adaptive_c3.py.
    All rules are benchmark-agnostic (no is_tpcds hardcode)."""
    if has_cte or n_fkfk is None:
        return pg if pg is not None else s2
    indexed = scenario.endswith("indexed")
    # R2: indexed + n_fkfk≥2
    if indexed and n_fkfk >= 2:
        return pg if pg is not None else s2
    # R3: pure structural (no is_tpcds hardcode)
    if n_fkfk == 0 and n_tables and n_tables >= 5:
        return pg if pg is not None else s2
    return s2 if s2 is not None else pg


def load_features():
    out = {}
    path = os.path.join(RESULTS, "c2_features.csv")
    if not os.path.exists(path):
        return out
    with open(path) as f:
        rdr = csv.DictReader(f)
        for r in rdr:
            key = (r['benchmark'], r['query_id'])
            try:
                n_fkfk = int(r['n_fkfk']) if r['n_fkfk'] else None
                n_tables = int(r['n_tables']) if r['n_tables'] else None
            except ValueError:
                n_fkfk = None; n_tables = None
            out[key] = {
                'has_cte': r.get('has_cte') == 'True',
                'n_fkfk': n_fkfk, 'n_tables': n_tables,
            }
    return out


def analyse(name, data, scenario_label, is_tpcds, features, lines):
    lines.append("\n" + "=" * 72)
    lines.append(f"SCENARIO: {name}  (multi-trial medians, single-trial fallback)")
    lines.append("=" * 72)

    # Build aligned arrays
    qids = sorted(data.keys(), key=lambda x: (len(x), x))
    pg_arr, s2_arr, c3_arr = [], [], []
    bench_label = "TPC-DS" if is_tpcds else "JOB"
    for qid in qids:
        pg, s2 = data[qid]
        # Look up feature for this query (TPC-DS uses int keys vs query-prefix sometimes)
        f = features.get((bench_label, qid)) or features.get((bench_label, qid.replace('query', ''))) or {}
        c3 = derive_c3(qid, pg, s2,
                       f.get('has_cte', False),
                       f.get('n_fkfk'),
                       f.get('n_tables'),
                       scenario_label, is_tpcds)
        pg_arr.append(pg); s2_arr.append(s2); c3_arr.append(c3)

    pg_full = replace_none(pg_arr)
    s2_full = replace_none(s2_arr)
    c3_full = replace_none(c3_arr)

    lines.append(f"  N queries: {len(qids)}")

    # Aggregate totals + bootstrap CI
    lines.append("\n  Aggregate totals (timeout = 300s):")
    for label, arr in [("PG-Native", pg_full), ("Simpli²", s2_full), ("C3", c3_full)]:
        lo, hi, pt = bootstrap_ci(arr)
        lines.append(f"    {label:<10}  total={pt:8.2f}s   95% CI=[{lo:7.2f}, {hi:7.2f}]")

    # Wilcoxon
    lines.append("\n  Paired Wilcoxon signed-rank (full set, timeouts as 300s):")
    pvals, tests = [], []
    for label, arr in [("Simpli²", s2_full), ("C3", c3_full)]:
        st, p, n = paired_wilcoxon(pg_full, arr)
        if p is not None:
            tests.append((label, st, p, n)); pvals.append(p)
    h = holm(pvals)
    for (label, st, p, n), hp in zip(tests, h):
        sig = "***" if hp < 0.001 else "**" if hp < 0.01 else "*" if hp < 0.05 else "ns"
        lines.append(f"    PG vs {label:<8}  W={st:>10.1f}   raw p={p:.4g}   "
                     f"Holm-adj p={hp:.4g}  {sig}  (n_nonzero={n})")

    # Wilcoxon excluding queries that timed out on either side
    valid = [(p, s) for p, s in zip(pg_arr, s2_arr) if p is not None and s is not None]
    if len(valid) >= 5:
        pgv = np.array([v[0] for v in valid])
        s2v = np.array([v[1] for v in valid])
        st, p, n = paired_wilcoxon(pgv, s2v)
        lines.append(f"\n  Wilcoxon excluding timeouts (n={len(valid)}):")
        if p is not None:
            sig = "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else "ns"
            lines.append(f"    PG vs Simpli²  W={st:>10.1f}   raw p={p:.4g}  {sig}")

    # Geometric mean speedup
    ratios = [(p / s) for p, s in valid if s > 0]
    if ratios:
        gm = geomean(ratios); am = statistics.mean(ratios)
        lines.append(f"\n  Speedup (Simpli² vs PG, valid pairs n={len(ratios)}):")
        lines.append(f"    Geometric mean: {gm:.4f}×    Arithmetic mean: {am:.4f}×")

    return qids, pg_arr, s2_arr, c3_arr


def q28b_sensitivity(data, lines):
    if '28b' not in data:
        return
    lines.append("\n" + "=" * 72)
    lines.append("Q28b SENSITIVITY (JOB-NI, multi-trial)")
    lines.append("=" * 72)
    pg28, s28 = data['28b']
    qids = sorted(data.keys(), key=lambda x: (len(x), x))
    pg_full = replace_none([data[q][0] for q in qids])
    s2_full = replace_none([data[q][1] for q in qids])
    pg_no = replace_none([data[q][0] for q in qids if q != '28b'])
    s2_no = replace_none([data[q][1] for q in qids if q != '28b'])
    lines.append(f"  Q28b alone:                 PG={pg28} Simpli²={s28}")
    lines.append(f"  Total INCLUDING Q28b:       PG={pg_full.sum():.2f}s   "
                 f"Simpli²={s2_full.sum():.2f}s   "
                 f"speedup={(pg_full.sum()-s2_full.sum())/pg_full.sum()*100:+.1f}%")
    lines.append(f"  Total EXCLUDING Q28b:       PG={pg_no.sum():.2f}s   "
                 f"Simpli²={s2_no.sum():.2f}s   "
                 f"speedup={(pg_no.sum()-s2_no.sum())/pg_no.sum()*100:+.1f}%")


def penalty_sweep(scen_data, sweep_values=(60, 120, 300, 600, 1200)):
    out = []
    for name, qids, pg_arr, s2_arr, c3_arr in scen_data:
        for P in sweep_values:
            pg_t = sum(t if t is not None else P for t in pg_arr)
            s2_t = sum(t if t is not None else P for t in s2_arr)
            c3_t = sum(t if t is not None else P for t in c3_arr)
            out.append({
                'scenario': name, 'penalty_s': P,
                'pg_total': round(pg_t, 2),
                's2_total': round(s2_t, 2),
                'c3_total': round(c3_t, 2),
                's2_speedup_pct': round((pg_t - s2_t) / pg_t * 100, 2) if pg_t > 0 else 0,
                'c3_speedup_pct': round((pg_t - c3_t) / pg_t * 100, 2) if pg_t > 0 else 0,
            })
    return out


def main():
    lines = []
    lines.append("Statistical Rigor Report (MULTI-TRIAL) — Simpli² Extension Project")
    lines.append("Generated by experiments/significance_multitrial.py")
    lines.append("Methodology: paired Wilcoxon (timeouts→300s), bootstrap 95% CI on totals,")
    lines.append("             geometric-mean speedup, Holm correction across S²/C3 tests.")
    lines.append("Source: results/{db}_results_{scen}_unified.csv (median where multi-trial,")
    lines.append("        single-trial fallback for queries skipped or failed in multi-trial).\n")

    features = load_features()
    scen_records = []

    for name, label, is_tpcds in [
        ("JOB-NI",   "nonindexed", False),
        ("JOB-IX",   "indexed",    False),
        ("TPC-DS-NI","nonindexed", True),
        ("TPC-DS-IX","indexed",    True),
    ]:
        db = "tpcds" if is_tpcds else "job"
        path = os.path.join(RESULTS, f"{db}_results_{label}_unified.csv")
        data = load_unified(path)
        if not data:
            continue
        qids, pg_arr, s2_arr, c3_arr = analyse(name, data, label, is_tpcds, features, lines)
        scen_records.append((name, qids, pg_arr, s2_arr, c3_arr))

        if name == "JOB-NI":
            q28b_sensitivity(data, lines)

    # Penalty sweep
    lines.append("\n" + "=" * 72)
    lines.append("PENALTY-SENSITIVITY SWEEP (multi-trial medians)")
    lines.append("=" * 72)
    rows = penalty_sweep(scen_records)
    out_csv = os.path.join(RESULTS, "penalty_sensitivity_multitrial.csv")
    with open(out_csv, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow(r)
    lines.append(f"  scenario     penalty   pg_total    s2_total    c3_total    s2_gain%    c3_gain%")
    lines.append("  " + "-" * 80)
    for r in rows:
        lines.append(f"  {r['scenario']:<11} {r['penalty_s']:>7}   "
                     f"{r['pg_total']:>9}   {r['s2_total']:>9}   "
                     f"{r['c3_total']:>9}   {r['s2_speedup_pct']:>8}   {r['c3_speedup_pct']:>8}")

    out_txt = os.path.join(RESULTS, "significance_multitrial.txt")
    with open(out_txt, "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Wrote: {out_txt}")
    print(f"Wrote: {out_csv}")


if __name__ == "__main__":
    main()
