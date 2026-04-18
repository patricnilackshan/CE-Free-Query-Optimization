#!/usr/bin/env python3
"""
Held-out evaluation of the C3 rule policy.

Methodology:
  C3's three rules use thresholds (n_fkfk ≥ 2 for R2, n_fkfk = 0 + n_tables ≥ 5
  for R3) that were derived from inspecting all 212 queries. To check whether
  the rules generalise, we re-derive the rules from a TRAIN benchmark only
  and evaluate on a held-out TEST benchmark.

Two protocols:
  (A) Train on JOB → Test on TPC-DS
  (B) Train on TPC-DS → Test on JOB

For each protocol:
  1. Search rule thresholds that minimise penalty on TRAIN.
  2. Apply the resulting rules to TEST queries.
  3. Compare TEST C3 totals to TEST pure-PG and pure-S² totals.

The threshold search is a small grid:
  R2 trigger: n_fkfk ∈ {1, 2, 3, ∞}  (∞ = R2 disabled)
  R3 trigger: n_tables ∈ {3, 4, 5, 6, 8, ∞}  (∞ = R3 disabled)
  R1 (CTE) is always on.

Output: results/c3_holdout.txt
"""

import csv, os, itertools

BASE = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS = os.path.join(BASE, "results")
TIMEOUT_S = 300.0


def load_features():
    out = {}
    path = os.path.join(RESULTS, "c2_features.csv")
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


def load_pg_s2(path):
    out = {}
    if not os.path.exists(path):
        return out
    with open(path) as f:
        for r in csv.DictReader(f):
            qid = r['query']
            try:
                pg = float(r['pg_native_s']) if r['pg_native_s'] else None
                s2 = float(r['simpli2_s'])    if r['simpli2_s']    else None
            except ValueError:
                continue
            out[qid] = (pg, s2)
    return out


def decide(has_cte, n_fkfk, n_tables, indexed, is_tpcds, r2_thresh, r3_thresh):
    """Generalised C3: rule R2 fires if indexed AND n_fkfk >= r2_thresh.
                       rule R3 fires if n_fkfk == 0 AND n_tables >= r3_thresh
                       (benchmark-agnostic — no is_tpcds hardcode).
    The is_tpcds parameter is retained for backward compatibility but no
    longer affects the routing decision.
    """
    if has_cte or n_fkfk is None:
        return 'pg'
    if indexed and r2_thresh is not None and n_fkfk >= r2_thresh:
        return 'pg'
    # R3 is now purely structural (consistent with paper's final form)
    if (r3_thresh is not None
            and n_fkfk == 0 and n_tables is not None and n_tables >= r3_thresh):
        return 'pg'
    return 'simpli2'


def evaluate(records, r2, r3):
    """Return total penalty for C3(r2,r3) over records."""
    total = 0.0
    for r in records:
        d = decide(r['has_cte'], r['n_fkfk'], r['n_tables'],
                   r['indexed'], r['is_tpcds'], r2, r3)
        if d == 'simpli2':
            t = r['s2'] if r['s2'] is not None else r['pg']
        else:
            t = r['pg'] if r['pg'] is not None else r['s2']
        total += t if t is not None else TIMEOUT_S
    return total


def build_records(bench_label, ni_pairs, ix_pairs, features):
    """Build flat list of (query, scenario) records with PG/S2/feature info."""
    out = []
    for indexed, pairs in [(False, ni_pairs), (True, ix_pairs)]:
        for qid, (pg, s2) in pairs.items():
            f = features.get((bench_label, qid), {})
            out.append({
                'qid': qid, 'indexed': indexed, 'is_tpcds': bench_label == 'TPC-DS',
                'pg': pg, 's2': s2,
                'has_cte': f.get('has_cte', False),
                'n_fkfk': f.get('n_fkfk'),
                'n_tables': f.get('n_tables'),
            })
    return out


def search_best_rules(records):
    """Grid search over (r2, r3) thresholds. Return (best_r2, best_r3, best_penalty)."""
    best = (None, None, float('inf'))
    R2 = [1, 2, 3, None]            # None = disable R2
    R3 = [3, 4, 5, 6, 8, None]      # None = disable R3
    for r2, r3 in itertools.product(R2, R3):
        pen = evaluate(records, r2, r3)
        if pen < best[2]:
            best = (r2, r3, pen)
    return best


def baseline_totals(records):
    pg = sum(r['pg'] if r['pg'] is not None else TIMEOUT_S for r in records)
    s2 = sum(r['s2'] if r['s2'] is not None else TIMEOUT_S for r in records)
    return pg, s2


def main():
    feats = load_features()
    job_ni = load_pg_s2(os.path.join(RESULTS, "job_results_nonindexed.csv"))
    job_ix = load_pg_s2(os.path.join(RESULTS, "job_results_indexed.csv"))
    tds_ni = load_pg_s2(os.path.join(RESULTS, "tpcds_results_nonindexed.csv"))
    # TPC-DS feature keys: 'N' (no prefix). Single-trial CSV uses 'N' too. OK.
    tds_ix = load_pg_s2(os.path.join(RESULTS, "tpcds_results_indexed.csv"))

    job_records  = build_records("JOB",    job_ni, job_ix, feats)
    tds_records  = build_records("TPC-DS", tds_ni, tds_ix, feats)

    lines = ["HELD-OUT C3 EVALUATION (leave-one-benchmark-out)",
             "=" * 70, "",
             "Methodology: derive C3 thresholds from TRAIN benchmark, evaluate on TEST.",
             "Grid search over R2 ∈ {1,2,3,disabled} × R3 ∈ {3,4,5,6,8,disabled}.",
             "Lower TEST penalty = better generalisation.", ""]

    # Reference: published C3 thresholds (R2=2, R3=5)
    pub_r2, pub_r3 = 2, 5

    # ── Protocol A: Train on JOB → Test on TPC-DS ──────────────────────
    lines += ["─" * 70,
              "PROTOCOL A — Train on JOB → Test on TPC-DS",
              "─" * 70, ""]
    train_pen_A = evaluate(job_records, pub_r2, pub_r3)
    best_r2_A, best_r3_A, best_pen_A = search_best_rules(job_records)
    test_pg, test_s2 = baseline_totals(tds_records)
    test_pub  = evaluate(tds_records, pub_r2, pub_r3)
    test_best = evaluate(tds_records, best_r2_A, best_r3_A)
    lines += [f"  Best rule on JOB train: R2={best_r2_A}, R3={best_r3_A}",
              f"    JOB train penalty (these rules): {best_pen_A:.2f}s",
              f"    JOB train penalty (published rules R2=2, R3=5): {train_pen_A:.2f}s",
              f"",
              f"  Apply best-on-JOB rules to TPC-DS test:",
              f"    TPC-DS PG total:           {test_pg:.2f}s",
              f"    TPC-DS S² total:           {test_s2:.2f}s",
              f"    TPC-DS C3 (JOB-tuned):     {test_best:.2f}s",
              f"    TPC-DS C3 (published):     {test_pub:.2f}s",
              f"",
              f"  Generalisation gap (lower=better): "
              f"{(test_best - test_pg) / test_pg * 100:+.1f}% vs PG  on held-out",
              ""]

    # ── Protocol B: Train on TPC-DS → Test on JOB ──────────────────────
    lines += ["─" * 70,
              "PROTOCOL B — Train on TPC-DS → Test on JOB",
              "─" * 70, ""]
    train_pen_B = evaluate(tds_records, pub_r2, pub_r3)
    best_r2_B, best_r3_B, best_pen_B = search_best_rules(tds_records)
    test_pg, test_s2 = baseline_totals(job_records)
    test_pub  = evaluate(job_records, pub_r2, pub_r3)
    test_best = evaluate(job_records, best_r2_B, best_r3_B)
    lines += [f"  Best rule on TPC-DS train: R2={best_r2_B}, R3={best_r3_B}",
              f"    TPC-DS train penalty (these rules): {best_pen_B:.2f}s",
              f"    TPC-DS train penalty (published rules R2=2, R3=5): {train_pen_B:.2f}s",
              f"",
              f"  Apply best-on-TPC-DS rules to JOB test:",
              f"    JOB PG total:           {test_pg:.2f}s",
              f"    JOB S² total:           {test_s2:.2f}s",
              f"    JOB C3 (TPC-DS-tuned):  {test_best:.2f}s",
              f"    JOB C3 (published):     {test_pub:.2f}s",
              f"",
              f"  Generalisation gap (lower=better): "
              f"{(test_best - test_pg) / test_pg * 100:+.1f}% vs PG  on held-out",
              ""]

    # ── In-sample reference ────────────────────────────────────────────
    all_records = job_records + tds_records
    in_sample_pen = evaluate(all_records, pub_r2, pub_r3)
    best_r2_all, best_r3_all, best_pen_all = search_best_rules(all_records)
    pg_all, s2_all = baseline_totals(all_records)
    lines += ["─" * 70,
              "IN-SAMPLE REFERENCE (all 412 query/scenario pairs, both benchmarks)",
              "─" * 70, "",
              f"  All-data best: R2={best_r2_all}, R3={best_r3_all}, penalty={best_pen_all:.2f}s",
              f"  Published rules: R2=2, R3=5, penalty={in_sample_pen:.2f}s",
              f"  PG total:        {pg_all:.2f}s",
              f"  S² total:        {s2_all:.2f}s",
              ""]

    lines += ["─" * 70, "INTERPRETATION", "─" * 70, "",
              "If the held-out TEST C3 number is close to TEST PG (gap < 5%), the rules",
              "GENERALISE — they encode workload-independent structural signals.",
              "If the gap is large (>10%), the rules OVERFIT the training corpus.",
              "",
              "Important caveat: the published rules R2=2, R3=5 were derived from the",
              "SAME 212 queries used here. The held-out test still measures whether",
              "the structural intuitions transfer across very different workloads.",
              ""]

    out_txt = os.path.join(RESULTS, "c3_holdout.txt")
    with open(out_txt, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nWrote: {out_txt}")


if __name__ == "__main__":
    main()
