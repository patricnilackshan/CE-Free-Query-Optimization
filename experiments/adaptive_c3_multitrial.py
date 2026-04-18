#!/usr/bin/env python3
"""
C3 Adaptive Selective Estimation — multi-trial variant.

Like adaptive_c3.py but reads from results/{db}_results_{scen}_unified.csv,
which uses multi-trial median where available and single-trial fallback
otherwise. Produces:
  results/c3_simulation_multitrial.csv
  results/c3_simulation_multitrial.txt

Same decision rule as the single-trial C3 (rules R1-R3 from C2 analysis).
"""

import csv, os
from adaptive_c3 import decide  # reuse the rule

BASE = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS = os.path.join(BASE, "results")

TIMEOUT_S = 300.0


def load_unified(path):
    """{qid: (pg, s2)} from unified CSV; None = failure (timeout-penalised in aggregate)."""
    out = {}
    if not os.path.exists(path):
        return out
    rows = {}
    with open(path) as f:
        for r in csv.DictReader(f):
            qid = r['query']; mode = r['mode']
            try:
                v = float(r['value']) if r['value'] else None
            except ValueError:
                v = None
            rows.setdefault(qid, {})[mode] = v
    for qid, m in rows.items():
        out[qid] = (m.get('PG-Native'), m.get('Simpli2'))
    return out


def load_features():
    out = {}
    path = os.path.join(RESULTS, "c2_features.csv")
    if not os.path.exists(path):
        return out
    with open(path) as f:
        for r in csv.DictReader(f):
            try:
                n_fkfk = int(r['n_fkfk']) if r['n_fkfk'] else None
                n_tables = int(r['n_tables']) if r['n_tables'] else None
            except ValueError:
                n_fkfk = None; n_tables = None
            out[(r['benchmark'], r['query_id'])] = {
                'has_cte': r.get('has_cte') == 'True',
                'n_fkfk': n_fkfk, 'n_tables': n_tables,
            }
    return out


def normalize_qid(qid, is_tpcds):
    """TPC-DS multi-trial uses 'queryN'; c2_features.csv uses 'N'. Strip prefix."""
    if is_tpcds and qid.startswith("query"):
        return qid[5:]
    return qid


def simulate_scenario(name, is_tpcds, indexed, data, features, enable_r4=False):
    rows = []
    pg_total = s2_total = c3_total = 0.0
    pg_to = s2_to = c3_to = 0
    bench_label = "TPC-DS" if is_tpcds else "JOB"
    for qid, (pg, s2) in data.items():
        feat_qid = normalize_qid(qid, is_tpcds)
        f = features.get((bench_label, feat_qid), {})
        d = decide(f.get('has_cte', False),
                   f.get('n_fkfk'),
                   f.get('n_tables'),
                   indexed, is_tpcds,
                   enable_r4=enable_r4)

        # Pick the timing the policy points at; if that side timed out, fall back to the other.
        if d == 'simpli2':
            t = s2 if s2 is not None else pg
        else:
            t = pg if pg is not None else s2
        c3 = t if t is not None else TIMEOUT_S

        pg_total += pg if pg is not None else TIMEOUT_S
        s2_total += s2 if s2 is not None else TIMEOUT_S
        c3_total += c3
        if pg is None: pg_to += 1
        if s2 is None: s2_to += 1
        if t is None:  c3_to += 1

        rows.append({
            'benchmark': bench_label, 'query_id': feat_qid, 'scenario': name,
            'has_cte': f.get('has_cte'),
            'n_fkfk': f.get('n_fkfk'), 'n_tables': f.get('n_tables'),
            'decision': d,
            'pg': pg, 's2': s2, 'c3': c3,
        })
    return rows, pg_total, s2_total, c3_total, pg_to, s2_to, c3_to


def main():
    feats = load_features()

    scenarios = [
        ("JOB-NI",    False, False, "job_results_nonindexed_unified.csv"),
        ("JOB-IX",    False, True,  "job_results_indexed_unified.csv"),
        ("TPC-DS-NI", True,  False, "tpcds_results_nonindexed_unified.csv"),
        ("TPC-DS-IX", True,  True,  "tpcds_results_indexed_unified.csv"),
    ]

    all_rows = []
    summary = []
    summary.append("C3 ADAPTIVE POLICY — MULTI-TRIAL SIMULATION")
    summary.append("=" * 70)
    summary.append("")
    summary.append("Source: per-query medians from {db}_{scen}_unified.csv (multi-trial")
    summary.append("        where available, single-trial fallback). Aggregate totals")
    summary.append("        substitute timeout (None) with 300s penalty.")
    summary.append("        Two policies compared: C3 (R1+R2+R3) and C3-v2 (R1+R2+R3+R4).")
    summary.append("        R4: JOB non-indexed + n_fkfk≥2 + n_tables≥8 → PG.")
    summary.append("")
    summary.append(f"  {'Scenario':<11}  {'PG':>10} {'S²':>10} {'C3':>10} {'C3-v2':>10}   "
                   f"{'C3 vs PG':>9} {'v2 vs PG':>9}")
    summary.append("  " + "-" * 75)

    overall = {'pg': 0, 's2': 0, 'c3': 0, 'c3v2': 0}
    for name, is_tpcds, indexed, csv_name in scenarios:
        path = os.path.join(RESULTS, csv_name)
        data = load_unified(path)
        if not data:
            continue
        rows, pg, s2, c3, pg_to, s2_to, c3_to = simulate_scenario(
            name, is_tpcds, indexed, data, feats, enable_r4=False)
        rows_v2, _, _, c3v2, _, _, _ = simulate_scenario(
            name, is_tpcds, indexed, data, feats, enable_r4=True)
        all_rows.extend(rows)
        pct_pg    = (pg - c3) / pg * 100 if pg > 0 else 0
        pct_pg_v2 = (pg - c3v2) / pg * 100 if pg > 0 else 0
        summary.append(f"  {name:<11}  {pg:>10.2f} {s2:>10.2f} {c3:>10.2f} {c3v2:>10.2f}   "
                       f"{pct_pg:>+8.1f}% {pct_pg_v2:>+8.1f}%")
        overall['pg'] += pg; overall['s2'] += s2; overall['c3'] += c3; overall['c3v2'] += c3v2

    pg, s2, c3, c3v2 = overall['pg'], overall['s2'], overall['c3'], overall['c3v2']
    summary.append("  " + "-" * 75)
    summary.append(f"  {'OVERALL':<11}  {pg:>10.2f} {s2:>10.2f} {c3:>10.2f} {c3v2:>10.2f}   "
                   f"{(pg-c3)/pg*100:>+8.1f}% {(pg-c3v2)/pg*100:>+8.1f}%")
    summary.append("")
    summary.append(f"  R4 saving over C3: {c3 - c3v2:+.2f}s "
                   f"({(c3-c3v2)/c3*100:+.2f}% improvement)")
    summary.append("")
    summary.append("Comparison to single-trial C3:")
    summary.append("  Single-trial overall: PG=14181.72  S²=24512.65  C3=13816.28  "
                   "(C3 +2.6% vs PG)")
    summary.append(f"  Multi-trial  overall: PG={pg:.2f}  S²={s2:.2f}  C3={c3:.2f}  "
                   f"(C3 {(pg-c3)/pg*100:+.1f}% vs PG)")

    out_csv = os.path.join(RESULTS, "c3_simulation_multitrial.csv")
    out_txt = os.path.join(RESULTS, "c3_simulation_multitrial.txt")
    with open(out_csv, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()))
        w.writeheader()
        for r in all_rows:
            w.writerow(r)
    with open(out_txt, "w") as f:
        f.write("\n".join(summary) + "\n")
    print("\n".join(summary))
    print(f"\nWrote: {out_csv}")
    print(f"Wrote: {out_txt}")


if __name__ == "__main__":
    main()
