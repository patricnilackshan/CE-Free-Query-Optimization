#!/usr/bin/env python3
"""
C3-v3 Family-Based Blind Held-Out Test
========================================

Same protocol as c3_v2_blind_test.py but for C3-v3 (R2 split into
R2a + R2b plus R4). The two new hyperparameters are:
  - r2_high: indexed AND n_fkfk ≥ r2_high → PG (must-route)
  - r2_low_max_tables (T): indexed AND 2 ≤ n_fkfk < r2_high
                           AND n_tables ≤ T → S² (recover wins)

We grid-search (r2_high, T) on the train-family set and apply to held-out.

Output: results/c3_v3_blind_test.txt
"""

import csv, os, itertools, random, re, statistics

BASE = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS = os.path.join(BASE, "results")
TIMEOUT_S = 300.0


def family_of(qid):
    m = re.match(r'^(\d+)', qid)
    return int(m.group(1)) if m else None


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
    if has_cte or n_fkfk is None:
        return 'pg'
    if indexed and n_fkfk >= 2:
        if n_fkfk >= r2_high:
            return 'pg'
        if n_tables is not None and n_tables <= r2_low_max_tables:
            pass  # fall through
        else:
            return 'pg'
    if is_tpcds and n_fkfk == 0 and n_tables is not None and n_tables >= 5:
        return 'pg'
    if (not is_tpcds and not indexed
            and n_fkfk >= r4_a
            and n_tables is not None and n_tables >= r4_b):
        return 'pg'
    return 'simpli2'


def evaluate(records, r2_high, r2_low_max_tables):
    total = 0.0
    for r in records:
        d = decide_v3(r['has_cte'], r['n_fkfk'], r['n_tables'],
                      r['indexed'], r['is_tpcds'],
                      r2_high, r2_low_max_tables)
        if d == 'simpli2':
            t = r['s2'] if r['s2'] is not None else r['pg']
        else:
            t = r['pg'] if r['pg'] is not None else r['s2']
        total += t if t is not None else TIMEOUT_S
    return total


def evaluate_v2_baseline(records):
    return evaluate(records, r2_high=2, r2_low_max_tables=-1)


def best_thresholds(records, A_grid=(3, 4, 5, 6), T_grid=(4, 5, 6, 7, 8)):
    """Returns (a, t, total). If no improvement, returns (2, -1, base)
    which evaluates the baseline (R2 with no R2b)."""
    base = evaluate_v2_baseline(records)
    best = (2, -1, base)  # equivalent to baseline (no R2b)
    for a, t in itertools.product(A_grid, T_grid):
        v = evaluate(records, r2_high=a, r2_low_max_tables=t)
        if v < best[2]:
            best = (a, t, v)
    return best


def build_records(scen_label, indexed, is_tpcds, data, features):
    out = []
    bench_label = "TPC-DS" if is_tpcds else "JOB"
    for qid, (pg, s2) in data.items():
        f = features.get((bench_label, normalize_qid(qid, is_tpcds)), {})
        fam = family_of(qid) if not is_tpcds else None
        out.append({
            'qid': qid, 'family': fam, 'scenario': scen_label,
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

    lines = ["C3-v3 BLIND HELD-OUT TEST (family-based JOB split)",
             "=" * 70, "",
             "Tests R2-split refinement (R2a + R2b) on top of R4.",
             "Reports gain of C3-v3 OVER C3-v2 baseline on held-out queries.",
             ""]

    # ── Protocol 1: Fixed split ──────────────────────────────────────
    lines += ["─" * 70,
              "PROTOCOL 1 — Fixed split (families 1-22 train, 23-33 blind)",
              "─" * 70, ""]
    train_fams = set(range(1, 23))
    test_fams  = set(range(23, 34))

    train_records = [r for r in all_records
                     if r['is_tpcds'] or (r['family'] in train_fams)]
    test_records_job = [r for r in all_records
                        if not r['is_tpcds'] and r['family'] in test_fams]
    other_records = [r for r in all_records if r['is_tpcds']]
    held_out_full = test_records_job + other_records

    # Best (r2_high, T) on train
    train_job_recs = [r for r in train_records if not r['is_tpcds']]
    a, t, train_total = best_thresholds(train_job_recs)
    lines.append(f"  Best on discovery: r2_high={a}, T={t}")

    base_blind_full = evaluate_v2_baseline(held_out_full)
    with_blind_full = evaluate(held_out_full, r2_high=a, r2_low_max_tables=t)
    base_blind_job = evaluate_v2_baseline(test_records_job)
    with_blind_job = evaluate(test_records_job, r2_high=a, r2_low_max_tables=t)
    lines.append(f"  Held-out blind JOB only:")
    lines.append(f"    C3-v2 baseline: {base_blind_job:.2f}s")
    lines.append(f"    C3-v3 with R2 split: {with_blind_job:.2f}s")
    lines.append(f"    Gain: {base_blind_job - with_blind_job:+.2f}s")
    lines.append("")
    lines.append(f"  Full held-out (blind JOB + all TPC-DS):")
    lines.append(f"    C3-v2 baseline: {base_blind_full:.2f}s")
    lines.append(f"    C3-v3: {with_blind_full:.2f}s")
    lines.append(f"    Gain: {base_blind_full - with_blind_full:+.2f}s")

    # ── Protocol 2: 20 random family splits ──────────────────────────
    lines += ["", "─" * 70,
              "PROTOCOL 2 — 20 random family splits (67/33%)",
              "─" * 70, ""]

    n_splits = 20
    rng = random.Random(42)
    fams = list(range(1, 34))
    blind_gains = []
    chosen = []
    for split_i in range(n_splits):
        rng.shuffle(fams)
        train_fams_r = set(fams[:22])
        test_fams_r  = set(fams[22:])
        train_recs = [r for r in all_records
                      if r['is_tpcds'] or (r['family'] in train_fams_r)]
        test_job   = [r for r in all_records
                      if not r['is_tpcds'] and r['family'] in test_fams_r]
        held_full  = test_job + [r for r in all_records if r['is_tpcds']]
        train_job  = [r for r in train_recs if not r['is_tpcds']]
        a_r, t_r, _ = best_thresholds(train_job)
        chosen.append((a_r, t_r))
        gain = evaluate_v2_baseline(held_full) - evaluate(held_full, a_r, t_r)
        blind_gains.append(gain)

    mean_g = statistics.mean(blind_gains)
    sd_g = statistics.stdev(blind_gains) if n_splits > 1 else 0.0
    se = sd_g / (n_splits ** 0.5)
    t_stat = mean_g / se if se > 0 else float('inf')
    if t_stat > 2.86: pval = "< 0.01"
    elif t_stat > 2.09: pval = "< 0.05"
    elif t_stat > 1.73: pval = "< 0.10"
    else: pval = "> 0.10"

    pos = sum(1 for g in blind_gains if g > 0)
    most_common = max(set(chosen), key=chosen.count)
    same = chosen.count(most_common)

    lines.append(f"  Across {n_splits} random family splits:")
    lines.append(f"    Mean blind gain over C3-v2: {mean_g:+.2f}s ± {sd_g:.2f}s")
    lines.append(f"    t({n_splits-1}) = {t_stat:.2f}, p {pval}")
    lines.append(f"    Splits with positive gain: {pos}/{n_splits}")
    lines.append(f"    Most common chosen (r2_high,T): {most_common}, "
                 f"chosen in {same}/{n_splits} splits")

    # ── Verdict ─────────────────────────────────────────────────────
    lines += ["", "─" * 70, "VERDICT", "─" * 70, ""]
    if mean_g > 0 and t_stat > 2.09:
        lines.append("  R2 refinement (C3-v3) GENERALISES.")
        lines.append("  Promote to recommended C3 variant.")
    elif mean_g > 0:
        lines.append("  R2 refinement shows positive but not statistically")
        lines.append("  significant gain. Marginal improvement; report as")
        lines.append("  'minor refinement' rather than headline change.")
    else:
        lines.append("  R2 refinement DOES NOT generalise.")
        lines.append("  In-sample gain was overfit. Stick with C3-v2.")

    out_txt = os.path.join(RESULTS, "c3_v3_blind_test.txt")
    with open(out_txt, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nWrote: {out_txt}")


if __name__ == "__main__":
    main()
