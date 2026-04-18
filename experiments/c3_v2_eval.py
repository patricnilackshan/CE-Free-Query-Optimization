#!/usr/bin/env python3
"""
C3-v2 Evaluation — propose R4 (JOB-NI guardrail) and grid-search its threshold.

Hypothesis (from c3_failure_analysis.txt):
  JOB non-indexed queries with high n_fkfk AND large n_tables show high
  multi-trial variance and lose badly to PG. Add R4:

    JOB AND non-indexed AND n_fkfk ≥ A AND n_tables ≥ B → PG

We grid-search (A, B) and report:
  - Penalty totals on single-trial AND multi-trial data
  - Best (A, B) per criterion
  - Compare to baseline C3 (R1+R2+R3 only)

Output: results/c3_v2_eval.txt
"""

import csv, os, itertools

BASE = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS = os.path.join(BASE, "results")
TIMEOUT_S = 300.0


def load_features():
    out = {}
    with open(os.path.join(RESULTS, "c2_features.csv")) as f:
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


def load_pg_s2(path):
    out = {}
    if not os.path.exists(path):
        return out
    with open(path) as f:
        for r in csv.DictReader(f):
            try:
                pg = float(r['pg_native_s']) if r['pg_native_s'] else None
                s2 = float(r['simpli2_s'])    if r['simpli2_s']    else None
            except ValueError:
                continue
            out[r['query']] = (pg, s2)
    return out


def load_unified(path):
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


def normalize_qid(qid, is_tpcds):
    return qid[5:] if is_tpcds and qid.startswith("query") else qid


def decide_v2(has_cte, n_fkfk, n_tables, indexed, is_tpcds, r4_a, r4_b):
    """C3-v2 with R4 = JOB-NI guardrail.
    r4_a = n_fkfk threshold (None = R4 disabled)
    r4_b = n_tables threshold
    """
    # R1: CTE/unparseable
    if has_cte or n_fkfk is None:
        return 'pg'
    # R2: indexed + n_fkfk ≥ 2
    if indexed and n_fkfk >= 2:
        return 'pg'
    # R3: TPC-DS + n_fkfk = 0 + n_tables ≥ 5
    if is_tpcds and n_fkfk == 0 and n_tables is not None and n_tables >= 5:
        return 'pg'
    # R4 (new): JOB non-indexed + high fkfk + many tables
    if (not is_tpcds and not indexed and r4_a is not None
            and n_fkfk >= r4_a
            and n_tables is not None and n_tables >= r4_b):
        return 'pg'
    return 'simpli2'


def evaluate(records, r4_a, r4_b):
    total = 0.0
    for r in records:
        d = decide_v2(r['has_cte'], r['n_fkfk'], r['n_tables'],
                      r['indexed'], r['is_tpcds'], r4_a, r4_b)
        if d == 'simpli2':
            t = r['s2'] if r['s2'] is not None else r['pg']
        else:
            t = r['pg'] if r['pg'] is not None else r['s2']
        total += t if t is not None else TIMEOUT_S
    return total


def build_records(bench, scen_pairs, features):
    """scen_pairs = [(scenario_label, indexed_bool, data_dict, is_tpcds_bool)]"""
    out = []
    for scen_label, indexed, data, is_tpcds in scen_pairs:
        bench_label = "TPC-DS" if is_tpcds else "JOB"
        for qid, (pg, s2) in data.items():
            f = features.get((bench_label, normalize_qid(qid, is_tpcds)), {})
            out.append({
                'qid': qid, 'scenario': scen_label,
                'indexed': indexed, 'is_tpcds': is_tpcds,
                'pg': pg, 's2': s2,
                'has_cte': f.get('has_cte', False),
                'n_fkfk': f.get('n_fkfk'),
                'n_tables': f.get('n_tables'),
            })
    return out


def grid_search(records, A_grid, B_grid):
    """Return list of (a, b, total). Includes a=None for baseline."""
    rows = []
    for a, b in itertools.product([None] + list(A_grid), B_grid):
        if a is None and b != B_grid[0]:
            continue  # baseline only counted once
        total = evaluate(records, a, b)
        rows.append((a, b, total))
    return rows


def main():
    feats = load_features()

    # Single-trial data
    st = []
    st += [("JOB-NI",   False, load_pg_s2(os.path.join(RESULTS, "job_results_nonindexed.csv")), False)]
    st += [("JOB-IX",   True,  load_pg_s2(os.path.join(RESULTS, "job_results_indexed.csv")),    False)]
    st += [("TPC-DS-NI",False, load_pg_s2(os.path.join(RESULTS, "tpcds_results_nonindexed.csv")), True)]
    st += [("TPC-DS-IX",True,  load_pg_s2(os.path.join(RESULTS, "tpcds_results_indexed.csv")),    True)]
    st_records = build_records("all", st, feats)

    # Multi-trial unified data
    mt = []
    mt += [("JOB-NI",   False, load_unified(os.path.join(RESULTS, "job_results_nonindexed_unified.csv")), False)]
    mt += [("JOB-IX",   True,  load_unified(os.path.join(RESULTS, "job_results_indexed_unified.csv")),    False)]
    mt += [("TPC-DS-NI",False, load_unified(os.path.join(RESULTS, "tpcds_results_nonindexed_unified.csv")), True)]
    mt += [("TPC-DS-IX",True,  load_unified(os.path.join(RESULTS, "tpcds_results_indexed_unified.csv")),    True)]
    mt_records = build_records("all", mt, feats)

    A_grid = [2, 3, 4, 5, 6]    # n_fkfk thresholds
    B_grid = [6, 7, 8, 9, 10, 12]  # n_tables thresholds

    lines = ["C3-v2 GRID SEARCH — adding R4 (JOB-NI guardrail)",
             "=" * 70, "",
             "Hypothesis: queries with `not indexed AND not TPC-DS AND",
             "  n_fkfk >= A AND n_tables >= B` show poor S² performance,",
             "  especially under multi-trial conditions. Add R4 to route them to PG.",
             ""]

    for label, records in [("SINGLE-TRIAL data", st_records),
                            ("MULTI-TRIAL data (unified medians)", mt_records)]:
        lines += ["─" * 70, label, "─" * 70, ""]
        baseline = evaluate(records, None, 0)
        lines.append(f"  Baseline (R1+R2+R3 only, no R4): {baseline:>10.2f}s")
        lines.append("")
        lines.append(f"  R4 grid: penalty total per (A, B). Best in bold-ish.")
        col_labels = " ".join(f"{b:>8d}" for b in B_grid)
        lines.append(f"  A\\B  | {col_labels}")
        lines.append(f"       | " + " ".join("--------" for _ in B_grid))
        best = (None, None, baseline, 0.0)
        for a in A_grid:
            row = []
            for b in B_grid:
                total = evaluate(records, a, b)
                gain = baseline - total
                row.append(total)
                if total < best[2]:
                    best = (a, b, total, gain)
            row_str = " ".join(f"{v:>8.1f}" for v in row)
            lines.append(f"  {a:>4} | " + row_str)
        lines.append("")
        lines.append(f"  BEST: A={best[0]} B={best[1]}  total={best[2]:.2f}s  "
                     f"gain vs baseline = {best[3]:+.2f}s "
                     f"({best[3]/baseline*100:+.2f}%)")
        lines.append("")

    # ── Per-scenario gain at best multi-trial setting ──────────────────
    # find best multi-trial (a,b)
    best_a = best_b = None
    best_total = float('inf')
    for a in A_grid:
        for b in B_grid:
            t = evaluate(mt_records, a, b)
            if t < best_total:
                best_total = t; best_a = a; best_b = b

    lines += ["─" * 70,
              f"PER-SCENARIO BREAKDOWN at best multi-trial R4: A={best_a} B={best_b}",
              "─" * 70, ""]
    for scen_label in ["JOB-NI", "JOB-IX", "TPC-DS-NI", "TPC-DS-IX"]:
        scen_records = [r for r in mt_records if r['scenario'] == scen_label]
        base_t = evaluate(scen_records, None, 0)
        new_t  = evaluate(scen_records, best_a, best_b)
        diff = base_t - new_t
        lines.append(f"  {scen_label:<12}  baseline={base_t:>9.2f}s  "
                     f"with-R4={new_t:>9.2f}s  Δ={diff:>+8.2f}s")

    out_txt = os.path.join(RESULTS, "c3_v2_eval.txt")
    with open(out_txt, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nWrote: {out_txt}")


if __name__ == "__main__":
    main()
