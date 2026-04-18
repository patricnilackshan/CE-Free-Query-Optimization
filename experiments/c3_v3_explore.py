#!/usr/bin/env python3
"""
C3-v3 Exploration — refine R2 into R2a + R2b.

R2 currently fires on ANY indexed query with n_fkfk≥2.
Hypothesis: split it into:
  - R2a: indexed AND n_fkfk ≥ A_high  → PG  (catastrophic; force PG)
  - R2b: indexed AND A_low ≤ n_fkfk < A_high AND n_tables < T → S²
                                              (recover small JOB-IX wins)

The held-out study earlier (c3_holdout.txt) showed best on TPC-DS-train
chose R2_threshold = 3, suggesting R2=2 may be over-conservative.

Workflow:
  1. With R1+R3+R4 enabled (R2 disabled), find the leak distribution
     — confirms which queries should be in R2a vs R2b.
  2. Grid-search (A_high, A_low, T) under the new R2-split policy.
  3. Compare to C3-v2 (R1+R2+R3+R4).

Output: results/c3_v3_explore.txt
"""

import csv, os, itertools, statistics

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


def decide_v3(has_cte, n_fkfk, n_tables, indexed, is_tpcds,
              r2_high, r2_low_max_tables,
              r4_a=2, r4_b=8):
    """C3-v3 with split R2.

    r2_high: n_fkfk ≥ r2_high (indexed) → PG  [must-route, catastrophic]
    r2_low_max_tables: n_fkfk in [2, r2_high) AND n_tables ≤ r2_low_max_tables → S²
                       (recover small wins from medium-fkfk indexed queries)
    All other indexed n_fkfk≥2 cases → PG (default conservative).
    """
    # R1: CTE / unparseable
    if has_cte or n_fkfk is None:
        return 'pg'

    # Split-R2 policy:
    if indexed and n_fkfk >= 2:
        if n_fkfk >= r2_high:
            return 'pg'   # R2a: catastrophic territory
        # else medium fkfk, indexed
        if n_tables is not None and n_tables <= r2_low_max_tables:
            # R2b: small-table indexed queries with medium fkfk → try S²
            pass  # fall through to non-PG path below
        else:
            return 'pg'   # R2 default: large-table indexed, route to PG

    # R3: TPC-DS star
    if is_tpcds and n_fkfk == 0 and n_tables is not None and n_tables >= 5:
        return 'pg'

    # R4: JOB-NI guardrail
    if (not is_tpcds and not indexed
            and n_fkfk >= r4_a
            and n_tables is not None and n_tables >= r4_b):
        return 'pg'

    return 'simpli2'


def evaluate(records, r2_high, r2_low_max_tables, r4_a=2, r4_b=8):
    total = 0.0
    for r in records:
        d = decide_v3(r['has_cte'], r['n_fkfk'], r['n_tables'],
                      r['indexed'], r['is_tpcds'],
                      r2_high, r2_low_max_tables, r4_a, r4_b)
        if d == 'simpli2':
            t = r['s2'] if r['s2'] is not None else r['pg']
        else:
            t = r['pg'] if r['pg'] is not None else r['s2']
        total += t if t is not None else TIMEOUT_S
    return total


def evaluate_v2_baseline(records, r4_a=2, r4_b=8):
    """C3-v2 baseline: original R2 (n_fkfk≥2 → PG) + R4."""
    return evaluate(records, r2_high=2, r2_low_max_tables=-1, r4_a=r4_a, r4_b=r4_b)


def build_records(scen_label, indexed, is_tpcds, data, features):
    out = []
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


def main():
    feats = load_features()
    all_records = []
    all_records += build_records("JOB-NI",   False, False,
                                 load_unified(os.path.join(RESULTS, "job_results_nonindexed_unified.csv")),
                                 feats)
    all_records += build_records("JOB-IX",   True,  False,
                                 load_unified(os.path.join(RESULTS, "job_results_indexed_unified.csv")),
                                 feats)
    all_records += build_records("TPC-DS-NI",False, True,
                                 load_unified(os.path.join(RESULTS, "tpcds_results_nonindexed_unified.csv")),
                                 feats)
    all_records += build_records("TPC-DS-IX",True,  True,
                                 load_unified(os.path.join(RESULTS, "tpcds_results_indexed_unified.csv")),
                                 feats)

    lines = ["C3-v3 EXPLORATION — refine R2 into R2a + R2b",
             "=" * 70, "",
             "Hypothesis: R2 currently fires on any indexed n_fkfk≥2 → PG.",
             "Split into:",
             "  R2a: indexed AND n_fkfk ≥ A_high → PG (must-route, catastrophic)",
             "  R2b: indexed AND 2 ≤ n_fkfk < A_high AND n_tables ≤ T → S²",
             "       (recover small wins from medium-fkfk indexed queries)",
             ""]

    # Baseline: C3-v2 (R1+R2+R3+R4) on multi-trial
    base = evaluate_v2_baseline(all_records)
    lines.append(f"  C3-v2 baseline (R2 fires on n_fkfk≥2): total = {base:.2f}s")
    lines.append("")

    # Grid search over (A_high, T)
    A_high_grid = [3, 4, 5, 6]
    T_grid      = [4, 5, 6, 7, 8]

    lines.append("  Grid search penalty totals (multi-trial unified):")
    col = " ".join(f"{T:>8d}" for T in T_grid)
    lines.append(f"  A_high\\T  | {col}")
    lines.append(f"           | " + " ".join("--------" for _ in T_grid))
    best = (None, None, base, 0.0)
    for A_h in A_high_grid:
        row = []
        for T in T_grid:
            t = evaluate(all_records, r2_high=A_h, r2_low_max_tables=T)
            row.append(t)
            gain = base - t
            if t < best[2]:
                best = (A_h, T, t, gain)
        lines.append(f"  A_h={A_h:<5} | " + " ".join(f"{v:>8.1f}" for v in row))
    lines.append("")
    lines.append(f"  BEST: A_high={best[0]}, T={best[1]}, total={best[2]:.2f}s, "
                 f"gain over C3-v2 = {best[3]:+.2f}s ({best[3]/base*100:+.2f}%)")
    lines.append("")

    # Per-scenario at best
    if best[0] is not None:
        lines.append(f"  Per-scenario at best:")
        for scen in ["JOB-NI", "JOB-IX", "TPC-DS-NI", "TPC-DS-IX"]:
            sr = [r for r in all_records if r['scenario'] == scen]
            base_s = evaluate_v2_baseline(sr)
            new_s  = evaluate(sr, r2_high=best[0], r2_low_max_tables=best[1])
            lines.append(f"    {scen:<11}  C3-v2={base_s:>9.2f}s  C3-v3={new_s:>9.2f}s  Δ={base_s-new_s:>+8.2f}s")

    # Inspect what queries got flipped from PG (R2) to S² (R2b)
    lines += ["", "─" * 70,
              "Queries flipped from PG→S² by R2b (at best thresholds):",
              "─" * 70, ""]
    if best[0] is not None:
        for r in all_records:
            d_v2 = 'pg' if (r['indexed'] and r['n_fkfk'] is not None
                            and r['n_fkfk'] >= 2) else None
            d_v3 = decide_v3(r['has_cte'], r['n_fkfk'], r['n_tables'],
                             r['indexed'], r['is_tpcds'],
                             best[0], best[1])
            if d_v2 == 'pg' and d_v3 == 'simpli2':
                pg = r['pg']; s2 = r['s2']
                pg_str = f"{pg:.2f}" if pg is not None else "TO"
                s2_str = f"{s2:.2f}" if s2 is not None else "TO"
                gain = (pg if pg else TIMEOUT_S) - (s2 if s2 else TIMEOUT_S)
                lines.append(f"    {r['scenario']:<10} {r['qid']:<8} "
                             f"n_fkfk={r['n_fkfk']:<2} n_tbl={r['n_tables']:<2}  "
                             f"PG={pg_str:>6} S²={s2_str:>6} → R2b saves {gain:+.2f}s")

    out_txt = os.path.join(RESULTS, "c3_v3_explore.txt")
    with open(out_txt, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nWrote: {out_txt}")


if __name__ == "__main__":
    main()
