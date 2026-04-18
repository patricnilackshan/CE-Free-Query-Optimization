#!/usr/bin/env python3
"""
C3 Failure Analysis — find queries where C3's routing decision leaks
significant time vs the oracle (the better of PG and S² for that query).

For each (query, scenario):
  oracle = min(pg, s2) using TIMEOUT_S for None
  c3_t  = the timing C3 actually picks (per the 3 rules)
  leak  = c3_t - oracle  (≥0; how much C3 lost vs the best-possible choice)

Outputs:
  results/c3_failure_analysis.txt — sorted top-leak queries with features
  results/c3_failure_analysis.csv — per-query detail

Two views:
  • Single-trial leaks
  • Multi-trial leaks (using unified medians)
"""

import csv, os, statistics
from adaptive_c3 import decide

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
                n_joins = int(r['n_joins']) if r['n_joins'] else None
                density = float(r['density']) if r['density'] else None
            except ValueError:
                n_fkfk = None; n_tables = None; n_joins = None; density = None
            out[(r['benchmark'], r['query_id'])] = {
                'has_cte': r.get('has_cte') == 'True',
                'n_fkfk': n_fkfk, 'n_tables': n_tables,
                'n_joins': n_joins, 'density': density,
            }
    return out


def load_pg_s2(path, qid_col='query'):
    out = {}
    if not os.path.exists(path):
        return out
    with open(path) as f:
        for r in csv.DictReader(f):
            qid = r[qid_col]
            try:
                pg = float(r['pg_native_s']) if r['pg_native_s'] else None
                s2 = float(r['simpli2_s'])    if r['simpli2_s']    else None
            except ValueError:
                continue
            out[qid] = (pg, s2)
    return out


def load_unified(path):
    """Returns {qid: (pg, s2)} from a *_unified.csv file."""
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
    if is_tpcds and qid.startswith("query"):
        return qid[5:]
    return qid


def analyse_scenario(name, is_tpcds, indexed, data, features, source_label):
    rows = []
    bench_label = "TPC-DS" if is_tpcds else "JOB"
    for qid, (pg, s2) in data.items():
        feat_qid = normalize_qid(qid, is_tpcds)
        f = features.get((bench_label, feat_qid), {})
        d = decide(f.get('has_cte', False),
                   f.get('n_fkfk'),
                   f.get('n_tables'),
                   indexed, is_tpcds)
        # actual C3 timing (with fallback if chosen side timed out)
        if d == 'simpli2':
            c3_t = s2 if s2 is not None else pg
        else:
            c3_t = pg if pg is not None else s2
        c3 = c3_t if c3_t is not None else TIMEOUT_S
        # oracle = best of pg/s2 (None → TIMEOUT)
        pg_pen = pg if pg is not None else TIMEOUT_S
        s2_pen = s2 if s2 is not None else TIMEOUT_S
        oracle = min(pg_pen, s2_pen)
        oracle_choice = 'pg' if pg_pen <= s2_pen else 'simpli2'
        leak = c3 - oracle
        rows.append({
            'source': source_label,
            'scenario': name,
            'benchmark': bench_label,
            'query_id': feat_qid,
            'has_cte': f.get('has_cte'),
            'n_fkfk': f.get('n_fkfk'),
            'n_tables': f.get('n_tables'),
            'n_joins': f.get('n_joins'),
            'density': f.get('density'),
            'pg_t': pg, 's2_t': s2,
            'c3_decision': d,
            'c3_t': c3,
            'oracle_choice': oracle_choice,
            'oracle_t': oracle,
            'leak_s': round(leak, 4),
        })
    return rows


def report_top_leaks(rows, label, top_n=20):
    """Print top-N queries by leak."""
    sorted_rows = sorted(rows, key=lambda r: -r['leak_s'])
    leaking = [r for r in sorted_rows if r['leak_s'] > 0.5]
    lines = [f"\n  Top {min(top_n, len(leaking))} leaks ({label}):",
             f"  {'Bench':<8} {'Scen':<6} {'Q':<8} {'leak':>7} "
             f"{'C3':>5} {'Oracle':>7} {'PG':>6} {'S²':>6} "
             f"{'fkfk':>5} {'tbl':>4} {'rule':<5}"]
    for r in leaking[:top_n]:
        # Identify which rule fired (or default)
        if r['has_cte'] or r['n_fkfk'] is None:
            rule = 'R1'
        elif (r['scenario'].endswith('IX') and r['n_fkfk'] >= 2):
            rule = 'R2'
        elif (r['n_fkfk'] == 0
              and r['n_tables'] is not None and r['n_tables'] >= 5):
            rule = 'R3'
        else:
            rule = 'def'
        pg_str = f"{r['pg_t']:.2f}" if r['pg_t'] is not None else "TO"
        s2_str = f"{r['s2_t']:.2f}" if r['s2_t'] is not None else "TO"
        c3_str = f"{r['c3_t']:.2f}"
        ora_str= f"{r['oracle_t']:.2f}"
        fkfk_str = str(r['n_fkfk']) if r['n_fkfk'] is not None else "·"
        tbl_str  = str(r['n_tables']) if r['n_tables'] is not None else "·"
        lines.append(f"  {r['benchmark']:<8} {r['scenario']:<6} "
                     f"{r['query_id']:<8} {r['leak_s']:>6.2f}s "
                     f"{c3_str:>5} {ora_str:>7} {pg_str:>6} {s2_str:>6} "
                     f"{fkfk_str:>5} {tbl_str:>4} {rule:<5}")
    total_leak = sum(r['leak_s'] for r in leaking)
    lines.append(f"  TOTAL leak across {len(leaking)} queries: {total_leak:.2f}s")
    return lines, leaking


def main():
    feats = load_features()

    # ── Single-trial sources ────────────────────────────────────────
    st = []
    st += analyse_scenario("JOB-NI",   False, False,
                           load_pg_s2(os.path.join(RESULTS, "job_results_nonindexed.csv")),
                           feats, "single")
    st += analyse_scenario("JOB-IX",   False, True,
                           load_pg_s2(os.path.join(RESULTS, "job_results_indexed.csv")),
                           feats, "single")
    st += analyse_scenario("TPC-DS-NI", True, False,
                           load_pg_s2(os.path.join(RESULTS, "tpcds_results_nonindexed.csv")),
                           feats, "single")
    st += analyse_scenario("TPC-DS-IX", True, True,
                           load_pg_s2(os.path.join(RESULTS, "tpcds_results_indexed.csv")),
                           feats, "single")

    # ── Multi-trial sources (unified medians) ───────────────────────
    mt = []
    mt += analyse_scenario("JOB-NI",   False, False,
                           load_unified(os.path.join(RESULTS, "job_results_nonindexed_unified.csv")),
                           feats, "multi")
    mt += analyse_scenario("JOB-IX",   False, True,
                           load_unified(os.path.join(RESULTS, "job_results_indexed_unified.csv")),
                           feats, "multi")
    mt += analyse_scenario("TPC-DS-NI", True, False,
                           load_unified(os.path.join(RESULTS, "tpcds_results_nonindexed_unified.csv")),
                           feats, "multi")
    mt += analyse_scenario("TPC-DS-IX", True, True,
                           load_unified(os.path.join(RESULTS, "tpcds_results_indexed_unified.csv")),
                           feats, "multi")

    out_csv = os.path.join(RESULTS, "c3_failure_analysis.csv")
    with open(out_csv, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(st[0].keys()))
        w.writeheader()
        for r in st + mt:
            w.writerow(r)

    # ── Report ─────────────────────────────────────────────────────
    out_lines = ["C3 FAILURE ANALYSIS — where C3 leaks vs oracle",
                 "=" * 70,
                 "",
                 "Methodology: for each (query, scenario), compare C3's chosen",
                 "timing against the oracle (best of PG and S²). The 'leak' is",
                 "C3_time − oracle_time (≥0). Identifies queries where a smarter",
                 "rule could have routed differently.",
                 "",
                 "rule code: R1=CTE/unparseable, R2=indexed+fkfk≥2,",
                 "           R3=TPC-DS+fkfk=0+tbl≥5, def=default→S²"]

    lines, st_leaks = report_top_leaks(st, "single-trial")
    out_lines += lines
    lines, mt_leaks = report_top_leaks(mt, "multi-trial")
    out_lines += lines

    # ── Per-rule leak attribution ─────────────────────────────────
    out_lines += ["", "─" * 70,
                  "Leak attribution by rule (across all 8 scenario records):",
                  "─" * 70]
    for src_label, all_rows in [("single-trial", st), ("multi-trial", mt)]:
        out_lines.append(f"\n  {src_label}:")
        by_rule = {}
        for r in all_rows:
            if r['has_cte'] or r['n_fkfk'] is None: rule = 'R1'
            elif r['scenario'].endswith('IX') and r['n_fkfk'] >= 2: rule = 'R2'
            elif r['n_fkfk']==0 and r['n_tables'] and r['n_tables']>=5: rule = 'R3'
            else: rule = 'default'
            by_rule.setdefault(rule, []).append(r['leak_s'])
        for rule in ['R1','R2','R3','default']:
            if rule not in by_rule: continue
            leaks = by_rule[rule]
            n = len(leaks); total = sum(leaks); positive = sum(1 for l in leaks if l > 0.5)
            out_lines.append(f"    {rule:<8} n={n:>3}  total_leak={total:>8.2f}s  "
                             f"queries_leaking>0.5s={positive}")

    # ── Patterns to spot ───────────────────────────────────────────
    out_lines += ["", "─" * 70,
                  "PATTERN HUNT — high-leak queries grouped by structural features",
                  "─" * 70, ""]
    for src_label, all_rows in [("single-trial", st), ("multi-trial", mt)]:
        out_lines.append(f"\n  {src_label} — high-leak queries (leak ≥ 5s) by (benchmark,scenario,n_fkfk,n_tables_bin):")
        big = [r for r in all_rows if r['leak_s'] >= 5.0]
        groups = {}
        for r in big:
            tbl_bin = (r['n_tables'] or 0) // 3 * 3  # bin by 3
            key = (r['benchmark'], r['scenario'], r['n_fkfk'], tbl_bin)
            groups.setdefault(key, []).append(r)
        sorted_groups = sorted(groups.items(),
                               key=lambda kv: -sum(r['leak_s'] for r in kv[1]))
        for key, items in sorted_groups[:12]:
            bench, scen, fkfk, tbin = key
            total = sum(r['leak_s'] for r in items)
            out_lines.append(f"    {bench:<8} {scen:<6} fkfk={fkfk}  "
                             f"tables in [{tbin},{tbin+2}]:  n={len(items)}  total_leak={total:.2f}s  "
                             f"qids={[r['query_id'] for r in items]}")

    out_txt = os.path.join(RESULTS, "c3_failure_analysis.txt")
    with open(out_txt, "w") as f:
        f.write("\n".join(out_lines) + "\n")
    print("\n".join(out_lines))
    print(f"\nWrote: {out_csv}")
    print(f"Wrote: {out_txt}")


if __name__ == "__main__":
    main()
