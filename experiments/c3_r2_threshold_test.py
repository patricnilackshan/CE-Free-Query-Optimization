#!/usr/bin/env python3
"""
Test R2 threshold raise: R2 fires when indexed AND n_fkfk ≥ A.
Currently A=2; try A=3.

Both in-sample and family-based blind test.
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


def decide(has_cte, n_fkfk, n_tables, indexed, is_tpcds, r2_threshold,
           r4_a=2, r4_b=8):
    """C3 with parameterised R2 threshold + R4 enabled."""
    if has_cte or n_fkfk is None:
        return 'pg'
    # R2 with parameterised threshold
    if indexed and n_fkfk >= r2_threshold:
        return 'pg'
    # R3
    if is_tpcds and n_fkfk == 0 and n_tables is not None and n_tables >= 5:
        return 'pg'
    # R4
    if (not is_tpcds and not indexed
            and n_fkfk >= r4_a
            and n_tables is not None and n_tables >= r4_b):
        return 'pg'
    return 'simpli2'


def evaluate(records, r2_threshold):
    total = 0.0
    for r in records:
        d = decide(r['has_cte'], r['n_fkfk'], r['n_tables'],
                   r['indexed'], r['is_tpcds'], r2_threshold)
        if d == 'simpli2':
            t = r['s2'] if r['s2'] is not None else r['pg']
        else:
            t = r['pg'] if r['pg'] is not None else r['s2']
        total += t if t is not None else TIMEOUT_S
    return total


def best_threshold(records, A_grid=(2, 3, 4, 5, 6)):
    best = (None, float('inf'))
    for a in A_grid:
        v = evaluate(records, a)
        if v < best[1]:
            best = (a, v)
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

    lines = ["R2 THRESHOLD RAISE TEST (R2 from n_fkfk≥2 to n_fkfk≥3)",
             "=" * 70, "",
             "Hypothesis: C2 analysis says all 9 algorithmic timeouts have",
             "n_fkfk ≥ 3, so loosening R2 from 2 to 3 should not let any",
             "catastrophic queries through, and may recover wins from",
             "n_fkfk=2 queries.",
             ""]

    # ── Sanity: which queries have indexed AND n_fkfk=2? ────────
    n_fkfk_2_indexed = [r for r in all_records
                        if r['indexed'] and r['n_fkfk'] == 2 and not r['is_tpcds']]
    lines.append(f"  Queries with indexed AND n_fkfk=2 (would flip from PG to S² under R2≥3):")
    lines.append(f"    n = {len(n_fkfk_2_indexed)}")
    flip_gain = 0
    timeout_count = 0
    for r in n_fkfk_2_indexed:
        pg = r['pg']; s2 = r['s2']
        if s2 is None: timeout_count += 1
        gain = (pg if pg else TIMEOUT_S) - (s2 if s2 else TIMEOUT_S)
        flip_gain += gain
    lines.append(f"    Total gain if all flipped: {flip_gain:+.2f}s")
    lines.append(f"    Catastrophic timeouts in this set: {timeout_count}")
    lines.append("")

    # ── In-sample comparison ───────────────────────────────────
    lines += ["─" * 70, "IN-SAMPLE COMPARISON", "─" * 70, ""]
    for thresh in [2, 3, 4, 5, 6]:
        t = evaluate(all_records, thresh)
        lines.append(f"  R2 threshold = {thresh}: total = {t:.2f}s")
    lines.append("")

    # Per-scenario at R2=3 vs R2=2 (C3-v2)
    lines.append("  Per-scenario, R2=2 (C3-v2) vs R2=3:")
    lines.append(f"    {'Scenario':<11} {'C3-v2':>10} {'R2=3':>10} {'Δ':>10}")
    for scen in ["JOB-NI", "JOB-IX", "TPC-DS-NI", "TPC-DS-IX"]:
        sr = [r for r in all_records if r['scenario'] == scen]
        v2 = evaluate(sr, 2); v3 = evaluate(sr, 3)
        lines.append(f"    {scen:<11} {v2:>10.2f} {v3:>10.2f} {v2-v3:>+10.2f}")
    lines.append("")

    # ── Family-based blind test ────────────────────────────────
    lines += ["─" * 70,
              "FAMILY-BASED BLIND TEST (20 random splits)",
              "─" * 70, ""]
    n_splits = 20
    rng = random.Random(42)
    fams = list(range(1, 34))
    blind_gains = []
    chosen_thresholds = []
    for _ in range(n_splits):
        rng.shuffle(fams)
        train_fams = set(fams[:22])
        test_fams  = set(fams[22:])
        train_recs = [r for r in all_records
                      if r['is_tpcds'] or (r['family'] in train_fams)]
        test_job   = [r for r in all_records
                      if not r['is_tpcds'] and r['family'] in test_fams]
        held_full  = test_job + [r for r in all_records if r['is_tpcds']]
        train_job  = [r for r in train_recs if not r['is_tpcds']]

        # baseline = R2=2 on held_full
        base = evaluate(held_full, 2)
        # find best R2 threshold on train (JOB only — affects only JOB-IX)
        best_a, _ = best_threshold(train_job)
        with_best = evaluate(held_full, best_a)
        blind_gains.append(base - with_best)
        chosen_thresholds.append(best_a)

    mean_g = statistics.mean(blind_gains)
    sd_g   = statistics.stdev(blind_gains) if n_splits > 1 else 0.0
    se = sd_g / (n_splits ** 0.5)
    t_stat = mean_g / se if se > 0 else float('inf')
    if t_stat > 2.86: pval = "< 0.01"
    elif t_stat > 2.09: pval = "< 0.05"
    elif t_stat > 1.73: pval = "< 0.10"
    else: pval = "> 0.10"

    pos = sum(1 for g in blind_gains if g > 0)
    most_common = max(set(chosen_thresholds), key=chosen_thresholds.count)
    same_count = chosen_thresholds.count(most_common)

    lines.append(f"  Across {n_splits} random family splits:")
    lines.append(f"    Mean blind gain over R2=2: {mean_g:+.2f}s ± {sd_g:.2f}s")
    lines.append(f"    t({n_splits-1}) = {t_stat:.2f}, p {pval}")
    lines.append(f"    Splits with positive gain: {pos}/{n_splits}")
    lines.append(f"    Most common chosen R2 threshold: {most_common} "
                 f"({same_count}/{n_splits} splits)")
    lines.append("")

    # ── Verdict ────────────────────────────────────────────────
    lines += ["─" * 70, "VERDICT", "─" * 70, ""]
    in_sample_gain = evaluate(all_records, 2) - evaluate(all_records, 3)
    lines.append(f"  In-sample (R2=3 vs R2=2): {in_sample_gain:+.2f}s")
    lines.append(f"  Blind held-out: {mean_g:+.2f}s ± {sd_g:.2f}s, p {pval}")
    if mean_g > 0 and t_stat > 2.09:
        lines.append("  → R2=3 GENERALISES. Recommend adopting.")
    elif mean_g > 0 and pos >= n_splits * 0.7:
        lines.append("  → R2=3 is positive in majority of splits but not")
        lines.append("    statistically robust. Marginal improvement.")
    else:
        lines.append("  → R2=3 does NOT generalise. Stick with R2=2.")

    out_txt = os.path.join(RESULTS, "c3_r2_threshold_test.txt")
    with open(out_txt, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nWrote: {out_txt}")


if __name__ == "__main__":
    main()
