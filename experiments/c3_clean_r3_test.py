#!/usr/bin/env python3
"""
Test R3 cleanup: drop the 'is_tpcds' check, leaving R3 as a purely
structural rule.

  Old R3: is_tpcds AND n_fkfk=0 AND n_tables>=5 → PG
  New R3: n_fkfk=0 AND n_tables>=5 → PG  (benchmark-agnostic)

Compare totals; family-based blind test for robustness.
"""

import csv, os, random, re, statistics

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


def decide(has_cte, n_fkfk, n_tables, indexed, is_tpcds, r3_clean=False):
    """C3 with optional R3 cleanup. R4 always enabled."""
    if has_cte or n_fkfk is None:
        return 'pg'
    if indexed and n_fkfk >= 2:
        return 'pg'
    # R3 — old (with is_tpcds) vs new (clean)
    if r3_clean:
        # Pure structural form
        if n_fkfk == 0 and n_tables is not None and n_tables >= 5:
            return 'pg'
    else:
        # Original form
        if is_tpcds and n_fkfk == 0 and n_tables is not None and n_tables >= 5:
            return 'pg'
    # R4
    if (not is_tpcds and not indexed
            and n_fkfk >= 2
            and n_tables is not None and n_tables >= 8):
        return 'pg'
    return 'simpli2'


def evaluate(records, r3_clean):
    total = 0.0
    for r in records:
        d = decide(r['has_cte'], r['n_fkfk'], r['n_tables'],
                   r['indexed'], r['is_tpcds'], r3_clean)
        if d == 'simpli2':
            t = r['s2'] if r['s2'] is not None else r['pg']
        else:
            t = r['pg'] if r['pg'] is not None else r['s2']
        total += t if t is not None else TIMEOUT_S
    return total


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

    lines = ["R3 CLEANUP TEST — drop 'is_tpcds' hardcode",
             "=" * 70, "",
             "Old R3: is_tpcds AND n_fkfk=0 AND n_tables>=5 → PG",
             "New R3: n_fkfk=0 AND n_tables>=5 → PG  (benchmark-agnostic)",
             "",
             "Difference: New R3 also fires on JOB queries with the same",
             "structural pattern (Q32a, Q32b in our data).",
             ""]

    # ── In-sample comparison ────────────────────────────────────
    lines += ["─" * 70, "IN-SAMPLE COMPARISON", "─" * 70, ""]
    old_total = evaluate(all_records, r3_clean=False)
    new_total = evaluate(all_records, r3_clean=True)
    lines.append(f"  Old R3 (with is_tpcds):    {old_total:.2f}s")
    lines.append(f"  New R3 (benchmark-agnostic): {new_total:.2f}s")
    lines.append(f"  Change: {old_total - new_total:+.2f}s")
    lines.append("")

    # Per-scenario
    lines.append("  Per-scenario breakdown:")
    lines.append(f"    {'Scenario':<11} {'Old R3':>10} {'New R3':>10}   {'Change':>9}")
    for scen in ["JOB-NI", "JOB-IX", "TPC-DS-NI", "TPC-DS-IX"]:
        sr = [r for r in all_records if r['scenario'] == scen]
        old_s = evaluate(sr, r3_clean=False)
        new_s = evaluate(sr, r3_clean=True)
        diff = old_s - new_s
        sign = "+" if diff >= 0 else ""
        lines.append(f"    {scen:<11} {old_s:>10.2f} {new_s:>10.2f}   {sign}{diff:>8.2f}")
    lines.append("")

    # Which queries get re-routed?
    lines.append("  Queries that switch from S²→PG under New R3:")
    for r in all_records:
        d_old = decide(r['has_cte'], r['n_fkfk'], r['n_tables'],
                       r['indexed'], r['is_tpcds'], r3_clean=False)
        d_new = decide(r['has_cte'], r['n_fkfk'], r['n_tables'],
                       r['indexed'], r['is_tpcds'], r3_clean=True)
        if d_old != d_new:
            pg = r['pg']; s2 = r['s2']
            pg_str = f"{pg:.4f}" if pg is not None else "TO"
            s2_str = f"{s2:.4f}" if s2 is not None else "TO"
            gain = (s2 if s2 else TIMEOUT_S) - (pg if pg else TIMEOUT_S)
            lines.append(f"    {r['scenario']:<11} {r['qid']:<8}  PG={pg_str:>8} S²={s2_str:>8} → New R3 saves {gain:+.4f}s")
    lines.append("")

    # ── Family-based blind test ────────────────────────────────
    lines += ["─" * 70,
              "FAMILY-BASED BLIND TEST (20 random splits)",
              "─" * 70, ""]
    n_splits = 20
    rng = random.Random(42)
    fams = list(range(1, 34))
    blind_gains = []
    for _ in range(n_splits):
        rng.shuffle(fams)
        train_fams = set(fams[:22])
        test_fams  = set(fams[22:])
        held_full = [r for r in all_records
                     if r['is_tpcds'] or (r['family'] in test_fams)]
        old_t = evaluate(held_full, r3_clean=False)
        new_t = evaluate(held_full, r3_clean=True)
        blind_gains.append(old_t - new_t)

    mean_g = statistics.mean(blind_gains)
    sd_g   = statistics.stdev(blind_gains) if n_splits > 1 else 0.0
    se = sd_g / (n_splits ** 0.5)
    t_stat = mean_g / se if se > 0 else float('inf')
    pos = sum(1 for g in blind_gains if g > 0)
    neg = sum(1 for g in blind_gains if g < 0)
    zero = n_splits - pos - neg

    lines.append(f"  Across {n_splits} random family splits:")
    lines.append(f"    Mean gain (Old R3 - New R3): {mean_g:+.4f}s ± {sd_g:.4f}s")
    lines.append(f"    Splits where new R3 saves time: {pos}/{n_splits}")
    lines.append(f"    Splits where new R3 loses time: {neg}/{n_splits}")
    lines.append(f"    Splits with no change:           {zero}/{n_splits}")
    lines.append("")

    # Verdict
    lines += ["─" * 70, "VERDICT", "─" * 70, ""]
    if mean_g > 0 and neg == 0:
        lines.append("  New R3 IS BETTER (or tied) on every split AND in aggregate.")
        lines.append("  ADOPT the benchmark-agnostic form. Methodologically cleaner.")
    elif mean_g >= 0 and neg == 0:
        lines.append("  New R3 is tied or better on every split.")
        lines.append("  ADOPT the benchmark-agnostic form (no harm done).")
    elif mean_g >= 0:
        lines.append("  New R3 is better on average but loses on some splits.")
        lines.append("  Marginal — consider adopting for cleaner methodology.")
    else:
        lines.append("  New R3 is worse on average. Keep the old form.")

    out_txt = os.path.join(RESULTS, "c3_clean_r3_test.txt")
    with open(out_txt, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nWrote: {out_txt}")


if __name__ == "__main__":
    main()
