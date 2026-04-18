#!/usr/bin/env python3
"""
Per-query C3 routing breakdown — which rule fired for each query.

Tags each query with the FIRST rule that triggered:
  R1 = CTE / unparseable / null features  → PG
  R2 = indexed AND n_fkfk ≥ 2             → PG
  R3 = n_fkfk = 0 AND n_tables ≥ 5  → PG  (benchmark-agnostic, post-cleanup)
  default                                  → S²

Outputs:
  results/c3_routing_breakdown.csv  — per-query routing detail
  results/c3_routing_summary.txt    — counts and savings by rule
"""

import csv, os
from adaptive_c3 import decide

BASE = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS = os.path.join(BASE, "results")
TIMEOUT_S = 300.0


def first_matching_rule(has_cte, n_fkfk, n_tables, indexed, is_tpcds):
    """Returns (rule_id, rule_label) for the first triggered rule, or 'default'."""
    if has_cte or n_fkfk is None:
        return ("R1", "CTE/unparseable → PG")
    if indexed and n_fkfk >= 2:
        return ("R2", "indexed + n_fkfk≥2 → PG")
    if n_fkfk == 0 and n_tables is not None and n_tables >= 5:
        return ("R3", "n_fkfk=0 + n_tables≥5 → PG")
    return ("default", "default → S²")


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


def main():
    feats = load_features()
    job_ni = load_pg_s2(os.path.join(RESULTS, "job_results_nonindexed.csv"))
    job_ix = load_pg_s2(os.path.join(RESULTS, "job_results_indexed.csv"))
    tds_ni = load_pg_s2(os.path.join(RESULTS, "tpcds_results_nonindexed.csv"))
    tds_ix = load_pg_s2(os.path.join(RESULTS, "tpcds_results_indexed.csv"))

    rows = []
    for bench, scen, indexed, data in [
        ("JOB",    "NI", False, job_ni),
        ("JOB",    "IX", True,  job_ix),
        ("TPC-DS", "NI", False, tds_ni),
        ("TPC-DS", "IX", True,  tds_ix),
    ]:
        is_tpcds = bench == "TPC-DS"
        for qid, (pg, s2) in data.items():
            f = feats.get((bench, qid), {})
            rule_id, rule_label = first_matching_rule(
                f.get('has_cte', False),
                f.get('n_fkfk'),
                f.get('n_tables'),
                indexed, is_tpcds)
            decision = 'pg' if rule_id != 'default' else 'simpli2'
            if decision == 'simpli2':
                t = s2 if s2 is not None else pg
                fallback_used = (s2 is None)
            else:
                t = pg if pg is not None else s2
                fallback_used = (pg is None)
            saving_vs_s2 = ((s2 if s2 is not None else TIMEOUT_S) -
                            (t if t is not None else TIMEOUT_S))
            saving_vs_pg = ((pg if pg is not None else TIMEOUT_S) -
                            (t if t is not None else TIMEOUT_S))
            rows.append({
                'benchmark': bench, 'scenario': scen, 'query_id': qid,
                'has_cte': f.get('has_cte'),
                'n_fkfk': f.get('n_fkfk'), 'n_tables': f.get('n_tables'),
                'rule': rule_id, 'rule_label': rule_label,
                'decision': decision,
                'pg_s': pg, 's2_s': s2,
                'c3_s': t, 'fallback_used': fallback_used,
                'saving_vs_pure_s2_s': round(saving_vs_s2, 4),
                'saving_vs_pure_pg_s': round(saving_vs_pg, 4),
            })

    out_csv = os.path.join(RESULTS, "c3_routing_breakdown.csv")
    with open(out_csv, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow(r)

    # Summary by rule
    summary = ["C3 Per-Query Routing Breakdown",
               "=" * 70, "",
               "Each query is tagged with the FIRST C3 rule that fires (or",
               "'default' if no rule triggers and the query routes to S²).",
               "Time saved vs. pure-S² and vs. pure-PG is computed using a",
               "300s penalty for timeouts.",
               ""]
    by_rule = {}
    for r in rows:
        key = (r['rule'], r['benchmark'], r['scenario'])
        by_rule.setdefault(key, []).append(r)

    summary.append(f"  {'Rule':<8} {'Bench':<7} {'Scen':<5} {'Queries':>8} "
                   f"{'Saved vs S²':>14} {'Saved vs PG':>14}")
    summary.append("  " + "-" * 65)
    for key in sorted(by_rule.keys()):
        rule_id, bench, scen = key
        items = by_rule[key]
        n = len(items)
        saved_s2 = sum(r['saving_vs_pure_s2_s'] for r in items)
        saved_pg = sum(r['saving_vs_pure_pg_s'] for r in items)
        summary.append(f"  {rule_id:<8} {bench:<7} {scen:<5} {n:>8} "
                       f"{saved_s2:>13.2f}s {saved_pg:>13.2f}s")

    # Aggregates per rule (across all scenarios)
    summary.append("")
    summary.append("By rule (all scenarios combined):")
    summary.append("  " + "-" * 60)
    rule_totals = {}
    for r in rows:
        rule_totals.setdefault(r['rule'], []).append(r)
    summary.append(f"  {'Rule':<10} {'Queries':>8} {'Saved vs S²':>14} {'Saved vs PG':>14}  Description")
    for rule_id in ['R1', 'R2', 'R3', 'default']:
        if rule_id not in rule_totals:
            continue
        items = rule_totals[rule_id]
        n = len(items)
        saved_s2 = sum(r['saving_vs_pure_s2_s'] for r in items)
        saved_pg = sum(r['saving_vs_pure_pg_s'] for r in items)
        label = items[0]['rule_label']
        summary.append(f"  {rule_id:<10} {n:>8} {saved_s2:>13.2f}s {saved_pg:>13.2f}s  {label}")

    # List specific queries each non-default rule catches
    summary += ["", "Specific queries caught by each non-default rule:", ""]
    for rule_id in ['R1', 'R2', 'R3']:
        if rule_id not in rule_totals:
            continue
        items = rule_totals[rule_id]
        sample = sorted(set(f"{r['benchmark']}-{r['scenario']}/Q{r['query_id']}" for r in items))
        summary.append(f"  {rule_id} ({items[0]['rule_label']}): n={len(items)}")
        for line in [", ".join(sample[i:i+8]) for i in range(0, len(sample), 8)]:
            summary.append(f"      {line}")
        summary.append("")

    out_txt = os.path.join(RESULTS, "c3_routing_summary.txt")
    with open(out_txt, "w") as f:
        f.write("\n".join(summary) + "\n")
    print("\n".join(summary))
    print(f"\nWrote: {out_csv}")
    print(f"Wrote: {out_txt}")


if __name__ == "__main__":
    main()
