#!/usr/bin/env python3
"""
C3-v2 Family-Based Blind Held-Out Test
=======================================

Stricter than 5-fold CV: split JOB queries by FAMILY (1-33).
  - Discovery set: families 1-22  (85 queries)
  - Blind test:    families 23-33 (28 queries)

This gives a stronger generalization test than random K-fold CV because
queries within a family share template structure (1a, 1b, 1c are variants
of the same base query). Random CV can land related queries in train and
test; family-based CV cannot.

Methodology:
  1. Build "discovery records" using ONLY queries from families 1-22.
  2. Grid-search R4 thresholds (A, B) on discovery — pick best.
  3. Apply chosen (A, B) to the 28 blind-test queries — measure gain.
  4. Report blind-test gain. This is the TRULY held-out number.

We also run multiple random family-splits for robustness, since the
specific 23-33 split could be lucky/unlucky.

Output: results/c3_v2_blind_test.txt
"""

import csv, os, itertools, random, re

BASE = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS = os.path.join(BASE, "results")
TIMEOUT_S = 300.0


# ── Query family extraction ────────────────────────────────────────
def family_of(qid):
    """JOB query 'NXm' (e.g., '14a', '28b') → family number N."""
    m = re.match(r'^(\d+)', qid)
    return int(m.group(1)) if m else None


# ── Load helpers ───────────────────────────────────────────────────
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


# ── Decision and evaluation ────────────────────────────────────────
def decide_v2(has_cte, n_fkfk, n_tables, indexed, is_tpcds, r4_a, r4_b):
    if has_cte or n_fkfk is None:
        return 'pg'
    if indexed and n_fkfk >= 2:
        return 'pg'
    if is_tpcds and n_fkfk == 0 and n_tables is not None and n_tables >= 5:
        return 'pg'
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


def best_thresholds(records, A_grid=range(2, 7), B_grid=range(6, 13)):
    best = (None, None, evaluate(records, None, 0))
    for a, b in itertools.product([None] + list(A_grid), B_grid):
        if a is None and b != B_grid[0]:
            continue
        t = evaluate(records, a, b)
        if t < best[2]:
            best = (a, b, t)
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


# ── Main protocol ─────────────────────────────────────────────────
def main():
    feats = load_features()

    # Build all records using multi-trial unified medians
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

    lines = ["C3-v2 BLIND HELD-OUT TEST (family-based JOB split)",
             "=" * 70, "",
             "Methodology: split JOB queries by family number; the rule template",
             "AND the threshold (A, B) are derived using ONLY discovery families,",
             "then applied to the held-out families. R4 is fixed in form (uses",
             "n_fkfk and n_tables as features); only thresholds are tuned.",
             "",
             "Note: TPC-DS records are always part of evaluation (R4 doesn't fire",
             "on them, but they affect aggregate totals).",
             ""]

    # ── Protocol 1: Fixed split (families 1-22 train, 23-33 test) ──
    lines += ["─" * 70,
              "PROTOCOL 1 — Fixed split: families 1-22 (discovery) vs 23-33 (blind)",
              "─" * 70, ""]
    train_fams = set(range(1, 23))
    test_fams  = set(range(23, 34))

    train_records = [r for r in all_records
                     if r['is_tpcds'] or (r['family'] in train_fams)]
    test_records_job  = [r for r in all_records
                         if not r['is_tpcds'] and r['family'] in test_fams]
    other_records = [r for r in all_records if r['is_tpcds']]
    held_out_full = test_records_job + other_records

    # Counts
    train_job_qids = sorted({r['qid'] for r in train_records if not r['is_tpcds']})
    test_job_qids  = sorted({r['qid'] for r in test_records_job})
    lines.append(f"  Discovery: {len(train_job_qids)} JOB queries (families 1-22)")
    lines.append(f"  Blind:     {len(test_job_qids)} JOB queries (families 23-33)")
    lines.append(f"  Blind queries: {test_job_qids}")
    lines.append("")

    # Find best (A, B) on discovery — JOB only (R4 doesn't affect TPC-DS)
    train_job_records = [r for r in train_records if not r['is_tpcds']]
    a, b, train_total = best_thresholds(train_job_records)
    lines.append(f"  Best on discovery: R4 = (A={a}, B={b})")
    lines.append("")

    # Evaluate baseline (no R4) and with-R4 on TWO things:
    #  (i)  blind JOB queries only — direct R4 effect
    #  (ii) blind JOB + all TPC-DS (full held-out) — overall comparison
    base_blind_job = evaluate(test_records_job, None, 0)
    with_blind_job = evaluate(test_records_job, a, b)
    base_held = evaluate(held_out_full, None, 0)
    with_held = evaluate(held_out_full, a, b)

    lines.append("  Blind held-out evaluation:")
    lines.append(f"    JOB blind queries only ({len(test_job_qids)} q × 2 scen = {len(test_records_job)} records):")
    lines.append(f"      baseline (no R4) total: {base_blind_job:.2f}s")
    lines.append(f"      with R4 ({a}, {b}) total: {with_blind_job:.2f}s")
    lines.append(f"      R4 gain on blind JOB:    {base_blind_job - with_blind_job:+.2f}s")
    lines.append("")
    lines.append(f"    Full held-out (blind JOB + all TPC-DS):")
    lines.append(f"      baseline: {base_held:.2f}s")
    lines.append(f"      with R4:  {with_held:.2f}s")
    lines.append(f"      R4 gain:  {base_held - with_held:+.2f}s")
    lines.append("")

    # ── Protocol 2: Random family splits (robustness) ──────────────
    lines += ["─" * 70,
              "PROTOCOL 2 — Random family splits (robustness check)",
              "─" * 70, "",
              "Repeat with N=20 random splits of the 33 JOB families into ~67/33%.",
              "Reports the distribution of blind held-out gains.",
              ""]

    n_splits = 20
    blind_gains_job = []
    blind_gains_full = []
    chosen_thresholds = []

    rng = random.Random(42)
    fams = list(range(1, 34))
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
        a_r, b_r, _ = best_thresholds(train_job)
        chosen_thresholds.append((a_r, b_r))

        gj = evaluate(test_job, None, 0) - evaluate(test_job, a_r, b_r)
        gf = evaluate(held_full, None, 0) - evaluate(held_full, a_r, b_r)
        blind_gains_job.append(gj)
        blind_gains_full.append(gf)

    # Stats
    import statistics
    mean_j = statistics.mean(blind_gains_job)
    sd_j   = statistics.stdev(blind_gains_job) if n_splits > 1 else 0.0
    mean_f = statistics.mean(blind_gains_full)
    sd_f   = statistics.stdev(blind_gains_full) if n_splits > 1 else 0.0

    # T-test against zero
    se_j = sd_j / (n_splits ** 0.5)
    t_j  = mean_j / se_j if se_j > 0 else float('inf')
    se_f = sd_f / (n_splits ** 0.5)
    t_f  = mean_f / se_f if se_f > 0 else float('inf')

    lines.append(f"  Across {n_splits} random family splits:")
    lines.append(f"    Blind-JOB gain:   mean = {mean_j:+.2f}s, SD = {sd_j:.2f}s, "
                 f"t = {t_j:.2f}")
    lines.append(f"    Full-held gain:   mean = {mean_f:+.2f}s, SD = {sd_f:.2f}s, "
                 f"t = {t_f:.2f}")
    pos_j = sum(1 for g in blind_gains_job if g > 0)
    pos_f = sum(1 for g in blind_gains_full if g > 0)
    lines.append(f"    Splits with positive blind-JOB gain: {pos_j}/{n_splits}")
    lines.append(f"    Splits with positive full-held gain:   {pos_f}/{n_splits}")
    lines.append("")
    lines.append(f"    Threshold stability: chose (A=2,B=8) in "
                 f"{sum(1 for t in chosen_thresholds if t == (2,8))}/{n_splits} splits.")

    # T-test threshold
    if t_f > 2.86: pval_f = "< 0.01"
    elif t_f > 2.09: pval_f = "< 0.05"
    elif t_f > 1.73: pval_f = "< 0.10"
    else: pval_f = "> 0.10"
    lines.append(f"    Full-held t-test p-value: {pval_f}")

    # ── Honest verdict ─────────────────────────────────────────────
    lines += ["", "─" * 70, "HONEST INTERPRETATION", "─" * 70, ""]
    lines.append("This is the strictest test we can run with our data.")
    lines.append("Each random split puts WHOLE QUERY FAMILIES into either")
    lines.append("discovery or blind test. Train and blind sets share NO")
    lines.append("query templates. The remaining caveat is that the rule's")
    lines.append("FORM (use n_fkfk and n_tables) was decided after seeing")
    lines.append("the full data — only thresholds are CV-tested.")
    lines.append("")
    lines.append("To eliminate even this caveat would require an entirely")
    lines.append("new benchmark (e.g., Star Schema Benchmark) — left as future")
    lines.append("work since loading SSB is outside this study's scope.")

    out_txt = os.path.join(RESULTS, "c3_v2_blind_test.txt")
    with open(out_txt, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nWrote: {out_txt}")


if __name__ == "__main__":
    main()
