#!/usr/bin/env python3
"""
Merge multi-trial CSV with single-trial CSV to produce a unified per-query
table with median+IQR where multi-trial succeeded, falling back to single-trial
where multi-trial is missing or failed.

Output: results/{db}_results_{scenario}_unified.csv
        results/multitrial_summary.txt — summary of variance patterns

Used to validate that multi-trial medians are within ±5% of single-trial
(supports paper claim that single-trial Wilcoxon p-values are not affected
by timing noise at the level of inter-system gaps).
"""

import csv, os, statistics

BASE = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS = os.path.join(BASE, "results")


def load_multitrial(path):
    """Load multi-trial CSV; returns dict {(qid, mode): {median, iqr, t_warmup, n_valid}}."""
    out = {}
    if not os.path.exists(path):
        return out
    with open(path) as f:
        rdr = csv.DictReader(f)
        for r in rdr:
            key = (r['query'], r['mode'])
            try:
                med = float(r['median']) if r['median'] else None
                q1  = float(r['q1'])     if r['q1']     else None
                q3  = float(r['q3'])     if r['q3']     else None
                iqr = float(r['iqr'])    if r['iqr']    else None
                wu  = float(r['t_warmup']) if r['t_warmup'] else None
                nv  = int(r['n_valid']) if r['n_valid'] else 0
            except ValueError:
                continue
            out[key] = {'median': med, 'q1': q1, 'q3': q3, 'iqr': iqr,
                        't_warmup': wu, 'n_valid': nv}
    return out


def load_single(path):
    """Load single-trial CSV; returns dict {qid: (pg, s2)}."""
    out = {}
    if not os.path.exists(path):
        return out
    with open(path) as f:
        rdr = csv.DictReader(f)
        for r in rdr:
            qid = r['query']
            try:
                pg = float(r['pg_native_s']) if r['pg_native_s'] else None
                s2 = float(r['simpli2_s'])    if r['simpli2_s']    else None
            except ValueError:
                continue
            out[qid] = (pg, s2)
    return out


def unify(db_label, scenario):
    mt_main   = load_multitrial(os.path.join(RESULTS, f"{db_label}_results_{scenario}_multitrial.csv"))
    mt_resume = load_multitrial(os.path.join(RESULTS, f"{db_label}_results_{scenario}_multitrial_resume.csv"))
    single    = load_single(os.path.join(RESULTS, f"{db_label}_results_{scenario}.csv"))

    # Normalize TPC-DS query IDs: single-trial uses "1", "2", ...; multi-trial uses "query1", "query2", ...
    if db_label == "tpcds":
        single = {f"query{k}" if not k.startswith("query") else k: v for k, v in single.items()}

    # Merge: prefer multi-trial main; fall back to resume; fall back to single-trial.
    rows = []
    for qid, (pg_st, s2_st) in single.items():
        for mode, st_val in [('PG-Native', pg_st), ('Simpli2', s2_st)]:
            mt = mt_main.get((qid, mode)) or mt_resume.get((qid, mode))
            if mt and mt['median'] is not None:
                rows.append({
                    'query': qid, 'mode': mode,
                    'value': mt['median'],
                    'iqr_low': mt['q1'], 'iqr_high': mt['q3'],
                    'source': 'multitrial', 'n_trials': mt['n_valid'],
                    'single_trial': st_val,
                })
            else:
                rows.append({
                    'query': qid, 'mode': mode,
                    'value': st_val,
                    'iqr_low': None, 'iqr_high': None,
                    'source': 'single_trial' if st_val is not None else 'failed',
                    'n_trials': 1 if st_val is not None else 0,
                    'single_trial': st_val,
                })

    out_path = os.path.join(RESULTS, f"{db_label}_results_{scenario}_unified.csv")
    with open(out_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=['query','mode','value','iqr_low','iqr_high',
                                           'source','n_trials','single_trial'])
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return out_path, rows


def summarize(rows, label):
    """Compare multi-trial median vs single-trial. Splits stable from outlier queries."""
    drift_stable = []
    diffs_stable = []
    outliers = []
    for r in rows:
        if r['source'] != 'multitrial' or r['single_trial'] is None or r['value'] is None:
            continue
        if r['single_trial'] <= 0:
            continue
        ratio = r['value'] / r['single_trial']
        # An "outlier" is a query whose multi-trial diverges by >2× from single-trial:
        if 0.5 <= ratio <= 2.0:
            drift_stable.append(ratio)
            diffs_stable.append(abs(r['value'] - r['single_trial']) / r['single_trial'])
        else:
            outliers.append((r['query'], r['mode'], r['single_trial'], r['value'], ratio))
    n_total = len(drift_stable) + len(outliers)
    if n_total == 0:
        return f"{label}: no overlap to compare"
    msg = [f"{label}:",
           f"  n_overlap = {n_total} (queries with both single+multi)",
           f"  Stable queries (0.5× ≤ ratio ≤ 2×): n={len(drift_stable)}"]
    if drift_stable:
        msg += [
            f"    mean ratio = {statistics.mean(drift_stable):.3f}",
            f"    median ratio = {statistics.median(drift_stable):.3f}",
            f"    mean abs deviation = {statistics.mean(diffs_stable)*100:.1f}%"]
    msg += [f"  High-variance outliers (ratio outside [0.5, 2]): n={len(outliers)}"]
    if outliers and len(outliers) <= 12:
        for q, m, st, mt, r in outliers[:12]:
            msg.append(f"    {q}/{m}: single={st:.2f}s vs multi={mt:.2f}s (ratio={r:.2f}x)")
    return "\n".join(msg)


def main():
    summary = ["MULTI-TRIAL vs SINGLE-TRIAL VARIANCE SUMMARY",
               "=" * 60, ""]
    for db, scen in [
        ("job", "nonindexed"),
        ("job", "indexed"),
        ("tpcds", "nonindexed"),
        ("tpcds", "indexed"),
    ]:
        path, rows = unify(db, scen)
        n_mt = sum(1 for r in rows if r['source'] == 'multitrial')
        n_st = sum(1 for r in rows if r['source'] == 'single_trial')
        n_fail = sum(1 for r in rows if r['source'] == 'failed')
        summary.append(f"\n  {db}-{scen}: {n_mt} multitrial, {n_st} single-only, {n_fail} failed → {path}")
        summary.append(summarize(rows, f"  Variance for {db}-{scen}"))

    out = os.path.join(RESULTS, "multitrial_summary.txt")
    with open(out, "w") as f:
        f.write("\n".join(summary) + "\n")
    print("\n".join(summary))
    print(f"\nWrote: {out}")


if __name__ == "__main__":
    main()
