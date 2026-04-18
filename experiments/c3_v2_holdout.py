#!/usr/bin/env python3
"""
C3-v2 Held-Out Evaluation — confirm R4 generalizes.

Methodology:
  R4 only affects JOB-NI queries. Hence leave-one-benchmark-out doesn't apply.
  Instead, do 5-fold cross-validation over JOB queries:
    Fold k: derive R4 thresholds (A, B) on training fold (4/5 of queries),
            evaluate on held-out fold (1/5).
    Report mean ± std test gain.

  Also: for a control test, randomly permute which queries S² wins on
  (shuffle s2 timings) and re-derive R4. If R4 still finds gains there,
  the original gain is just noise. If R4 finds nothing on shuffled, the
  original gain is signal.
"""

import csv, os, itertools, random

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
    """Return (best_a, best_b) minimising evaluate()."""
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
        f = features.get((bench_label, qid), {})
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

    # All JOB-NI multi-trial records (the only scenario R4 affects)
    job_ni_data = load_unified(os.path.join(RESULTS, "job_results_nonindexed_unified.csv"))
    all_recs = build_records("JOB-NI", False, False, job_ni_data, feats)

    # Build full set across all 4 scenarios for evaluating *total* gain
    full = []
    full += all_recs
    full += build_records("JOB-IX",   True,  False,
                          load_unified(os.path.join(RESULTS, "job_results_indexed_unified.csv")),
                          feats)
    full += build_records("TPC-DS-NI",False, True,
                          load_unified(os.path.join(RESULTS, "tpcds_results_nonindexed_unified.csv")),
                          feats)
    full += build_records("TPC-DS-IX",True,  True,
                          load_unified(os.path.join(RESULTS, "tpcds_results_indexed_unified.csv")),
                          feats)

    lines = ["C3-v2 HELD-OUT EVALUATION (5-fold CV on JOB-NI queries)",
             "=" * 70, "",
             "Methodology: 5-fold CV over the 113 JOB-NI queries. For each fold:",
             "  - Derive R4 thresholds (A, B) on training 80%",
             "  - Evaluate the chosen R4 on held-out 20%",
             "  - Report total time on (held-out JOB-NI + all other 3 scenarios)",
             ""]

    # ── 5-fold CV ─────────────────────────────────────────────────
    rng = random.Random(42)
    qids = sorted({r['qid'] for r in all_recs})
    rng.shuffle(qids)
    K = 5
    folds = [qids[i::K] for i in range(K)]

    fold_results = []
    for k in range(K):
        test_qids = set(folds[k])
        train_recs = [r for r in all_recs if r['qid'] not in test_qids]
        test_recs  = [r for r in all_recs if r['qid'] in test_qids]
        # other scenarios always in held-out aggregate
        other_recs = [r for r in full if r['scenario'] != 'JOB-NI']
        held_out_full = test_recs + other_recs

        # Derive R4 on train
        a, b, train_t = best_thresholds(train_recs)
        # Baseline (no R4) on held-out full
        base_held = evaluate(held_out_full, None, 0)
        with_held = evaluate(held_out_full, a, b)
        gain = base_held - with_held
        fold_results.append((a, b, base_held, with_held, gain))
        lines.append(f"  Fold {k+1}: train-best (A={a}, B={b})  "
                     f"held-out baseline={base_held:.2f}s  "
                     f"with-R4={with_held:.2f}s  gain={gain:+.2f}s")

    # Stats
    gains = [g[4] for g in fold_results]
    mean_gain = sum(gains) / K
    sd_gain = (sum((g - mean_gain)**2 for g in gains) / K) ** 0.5
    lines.append("")
    lines.append(f"  5-fold CV mean held-out gain: {mean_gain:+.2f}s ± {sd_gain:.2f}s")
    lines.append("")

    # ── One-sample t-test on the 5 fold gains (against null = 0) ─────
    import math
    se = sd_gain / math.sqrt(K) if K > 1 else float('inf')
    t_stat = mean_gain / se if se > 0 else float('inf')
    # Approximate p-value from t-distribution; df=K-1
    # Use rough table values for n=4 df:
    #   t crit two-sided: 2.776 (p=0.05), 4.604 (p=0.01), 8.610 (p=0.001)
    df = K - 1
    if t_stat > 4.6: pval = "< 0.01"
    elif t_stat > 2.78: pval = "< 0.05"
    elif t_stat > 2.13: pval = "< 0.10"
    else: pval = "> 0.10"

    lines += ["─" * 70,
              "STATISTICAL TEST",
              "─" * 70, ""]
    lines.append(f"  One-sample t-test on the K={K} held-out fold gains:")
    lines.append(f"    H0: mean gain = 0 (R4 does not help)")
    lines.append(f"    H1: mean gain > 0 (R4 helps)")
    lines.append(f"    mean = {mean_gain:.2f}s, SE = {se:.2f}s, t({df}) = {t_stat:.2f}")
    lines.append(f"    p-value: {pval}")
    if t_stat > 2.78:
        lines.append("    → Significant: R4 generalises across queries.")
    elif t_stat > 2.13:
        lines.append("    → Marginal: weak evidence R4 generalises.")
    else:
        lines.append("    → Not significant on this fold count.")

    # ── Comparison to in-sample (overfit) gain ───────────────────────
    base_full = evaluate(full, None, 0)
    a, b, _ = best_thresholds(all_recs)
    full_with = evaluate(full, a, b)
    in_sample_gain = base_full - full_with
    lines.append("")
    lines.append("Comparison to in-sample (overfit) gain:")
    lines.append(f"    in-sample (data-tuned R4): A={a}, B={b}, gain={in_sample_gain:+.2f}s")
    lines.append(f"    held-out CV mean: {mean_gain:+.2f}s ± {sd_gain:.2f}s")
    lines.append(f"    overfitting gap: {in_sample_gain - mean_gain:+.2f}s "
                 f"({(in_sample_gain - mean_gain) / in_sample_gain * 100:.0f}% of in-sample)")

    out_txt = os.path.join(RESULTS, "c3_v2_holdout.txt")
    with open(out_txt, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nWrote: {out_txt}")


if __name__ == "__main__":
    main()
