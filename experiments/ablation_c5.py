"""
C5 Ablation Study — Effect of C6 Topology Features
====================================================
Trains two C5 variants and compares them:
  - C5-base:  7 features  (structural only, no C6 topology, no interactions)
  - C5-full:  12 features  (with C6 topology + interactions)

NOTE: schema_type and its interaction with star_score were removed in the
post-audit cleanup, so feature counts are 7 (was 8) and 12 (was 14).

Reports accuracy difference and simulation penalty difference.

Usage:
  conda run -n db-internals python experiments/ablation_c5.py

Output: printed to stdout + results/c5_ablation.txt
"""

import os, csv, sys
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.model_selection import StratifiedKFold

BASE        = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS_DIR = os.path.join(BASE, "results")

sys.path.insert(0, os.path.join(BASE, "experiments"))
from classifier_c5 import (load_features, load_results, build_training_set,
                             QueryClassifier, simulate_c5,
                             JOB_NI_CSV, JOB_IX_CSV, TPCDS_NI_CSV, TPCDS_IX_CSV,
                             TIMEOUT_S)

OUT_TXT = os.path.join(RESULTS_DIR, "c5_ablation.txt")

TOPOLOGY_FEATURES = ['dc_max', 'star_score', 'fkfk_clique_density']
INTERACTION_NAMES = ['n_fkfk_x_has_index', 'n_tables_x_has_index', 'star_score_x_schema_type']


def train_variant(X, y, meta, feature_mask, label, cv_folds=5):
    """Train logistic regression on subset of features selected by mask."""
    X_sub = X[:, feature_mask]
    scaler = StandardScaler()
    Xs     = scaler.fit_transform(X_sub)

    # Tune C
    best_C, best_pen = 1.0, float('inf')
    for C in [0.01, 0.1, 1.0, 5.0, 10.0]:
        skf = StratifiedKFold(n_splits=cv_folds, shuffle=True, random_state=42)
        pens = []
        for tr, va in skf.split(Xs, y):
            clf = LogisticRegression(C=C, solver='lbfgs', max_iter=1000,
                                     class_weight='balanced', random_state=42)
            clf.fit(Xs[tr], y[tr])
            probs = clf.predict_proba(Xs[va])[:, 1]
            pen = sum(
                (m['s2_t'] if m['s2_t'] is not None else TIMEOUT_S)
                if p > 0.5 else m['pg_t']
                for p, m in zip(probs, [meta[i] for i in va])
            )
            pens.append(pen)
        mean_pen = float(np.mean(pens))
        if mean_pen < best_pen:
            best_pen, best_C = mean_pen, C

    model = LogisticRegression(C=best_C, solver='lbfgs', max_iter=1000,
                                class_weight='balanced', random_state=42)
    model.fit(Xs, y)
    train_acc = float((model.predict(Xs) == y).mean())

    # CV accuracy
    skf   = StratifiedKFold(n_splits=cv_folds, shuffle=True, random_state=42)
    accs  = []
    ix_accs = []
    for tr, va in skf.split(Xs, y):
        clf = LogisticRegression(C=best_C, solver='lbfgs', max_iter=1000,
                                  class_weight='balanced', random_state=42)
        clf.fit(Xs[tr], y[tr])
        preds = clf.predict(Xs[va])
        accs.append((preds == y[va]).mean())
        ix_idx = [i for i in range(len(va))
                  if meta[va[i]]['benchmark'] == 'JOB' and meta[va[i]]['has_index']]
        if ix_idx:
            ix_accs.append((preds[ix_idx] == y[va[ix_idx]]).mean())

    cv_acc    = float(np.mean(accs))
    cv_ix_acc = float(np.mean(ix_accs)) if ix_accs else float('nan')

    print(f"\n  {label} (C={best_C}, {X_sub.shape[1]} features):")
    print(f"    Train accuracy:   {train_acc*100:.1f}%")
    print(f"    CV accuracy:      {cv_acc*100:.1f}%")
    print(f"    CV JOB-IX acc:    {cv_ix_acc*100:.1f}%")
    return model, scaler, best_C, train_acc, cv_acc, cv_ix_acc


def simulate_variant(model, scaler, feature_mask, feat_rows,
                     job_ni, job_ix, tpcds_ni, tpcds_ix):
    """Simulate the model on all 4 scenarios, return total penalty."""
    feat_map = {'JOB': {}, 'TPC-DS': {}}
    for r in feat_rows:
        feat_map[r['benchmark']][r['query_id']] = {
            'has_cte':             r['has_cte'] == 'True',
            'n_fkfk':              int(r['n_fkfk'])   if r['n_fkfk']   else None,
            'n_fkpk':              int(r['n_fkpk'])   if r['n_fkpk']   else None,
            'n_tables':            int(r['n_tables'])  if r['n_tables'] else None,
            'n_joins':             int(r['n_joins'])   if r['n_joins']  else None,
            'fkfk_frac':           float(r['fkfk_frac'] or 0),
            'density':             float(r['density'] or 0),
            'dc_max':              float(r.get('dc_max') or 0),
            'star_score':          float(r.get('star_score') or 0),
            'fkfk_clique_density': float(r.get('fkfk_clique_density') or 0),
        }

    FEATURE_NAMES_ALL = [
        'n_tables', 'n_joins', 'n_fkpk', 'n_fkfk', 'fkfk_frac', 'density',
        'has_index', 'schema_type',
        'dc_max', 'star_score', 'fkfk_clique_density',
        'n_fkfk_x_has_index', 'n_tables_x_has_index', 'star_score_x_schema_type',
    ]

    def decide(feats, is_indexed, is_tpcds):
        if feats.get('has_cte') or feats.get('n_fkfk') is None:
            return 'pg'
        n_tables  = float(feats.get('n_tables', 0) or 0)
        n_joins   = float(feats.get('n_joins', 0) or 0)
        n_fkpk    = float(feats.get('n_fkpk', 0) or 0)
        n_fkfk    = float(feats.get('n_fkfk', 0) or 0)
        fkfk_frac = float(feats.get('fkfk_frac', 0) or 0)
        density   = float(feats.get('density', 0) or 0)
        has_ix    = 1.0 if is_indexed else 0.0
        schema    = 1.0 if is_tpcds else 0.0
        dc_max    = float(feats.get('dc_max', 0) or 0)
        star_sc   = float(feats.get('star_score', 0) or 0)
        fkfk_cd   = float(feats.get('fkfk_clique_density', 0) or 0)
        full_vec  = [n_tables, n_joins, n_fkpk, n_fkfk, fkfk_frac, density,
                     has_ix, schema, dc_max, star_sc, fkfk_cd,
                     n_fkfk * has_ix, n_tables * has_ix, star_sc * schema]
        x_sub = np.array([[full_vec[i] for i in feature_mask]])
        xs    = scaler.transform(x_sub)
        p     = model.predict_proba(xs)[0, 1]
        return 'simpli2' if p > 0.5 else 'pg'

    total = 0.0
    for bench, ni_res, ix_res, is_tpcds in [
        ('JOB',    job_ni,   job_ix,   False),
        ('TPC-DS', tpcds_ni, tpcds_ix, True),
    ]:
        fmap = feat_map[bench]
        for qid in sorted(set(ni_res) | set(ix_res), key=lambda x: (len(str(x)), str(x))):
            f = fmap.get(qid, {})
            for is_ix, res in [(False, ni_res.get(qid, {})), (True, ix_res.get(qid, {}))]:
                pg_t = res.get('pg'); s2_t = res.get('s2')
                if pg_t is None:
                    continue
                dec = decide(f, is_ix, is_tpcds)
                if dec == 'simpli2':
                    total += s2_t if s2_t is not None else TIMEOUT_S
                else:
                    total += pg_t
    return total


def main():
    print("Loading data...")
    feat_rows = load_features()
    job_ni    = load_results(JOB_NI_CSV);  job_ix   = load_results(JOB_IX_CSV)
    tpcds_ni  = load_results(TPCDS_NI_CSV); tpcds_ix = load_results(TPCDS_IX_CSV)
    X, y, meta = build_training_set(feat_rows, job_ni, job_ix, tpcds_ni, tpcds_ix)
    print(f"  {len(X)} samples, {int(y.sum())} S²-wins")

    # Feature indices (after schema_type removal, 12 total)
    # Order: [n_tables, n_joins, n_fkpk, n_fkfk, fkfk_frac, density, has_index,
    #         dc_max, star_score, fkfk_clique_density,
    #         n_fkfk×has_index, n_tables×has_index]
    # Base 7:  [0..6]  (no C6 topology, no interactions)
    # Full 12: all
    base_mask  = list(range(7))                   # 7 base features, no C6
    full_mask  = list(range(12))                  # 12 features, all

    lines = []
    def p(s=''):
        print(s); lines.append(s)

    p("=" * 60)
    p("C5 ABLATION STUDY — Effect of C6 Topology Features")
    p("=" * 60)
    p(f"  Samples: {len(X)}  |  S²-wins: {int(y.sum())} ({y.mean()*100:.0f}%)")
    p()
    p("Training variants...")

    m_base,  sc_base,  C_base,  ta_base,  cv_base,  ix_base  = train_variant(
        X, y, meta, base_mask, "C5-base (8 features, no topology)")
    m_full,  sc_full,  C_full,  ta_full,  cv_full,  ix_full  = train_variant(
        X, y, meta, full_mask, "C5-full (14 features, with topology)")

    p()
    p("Simulating on all 4 benchmark scenarios...")
    pen_base = simulate_variant(m_base, sc_base, base_mask, feat_rows,
                                 job_ni, job_ix, tpcds_ni, tpcds_ix)
    pen_full = simulate_variant(m_full, sc_full, full_mask, feat_rows,
                                 job_ni, job_ix, tpcds_ni, tpcds_ix)

    p()
    p("=" * 60)
    p("ABLATION RESULTS")
    p("=" * 60)
    p(f"  {'Variant':<30} {'CV acc':>8} {'JOB-IX':>8} {'Penalty':>12}")
    p(f"  {'-'*60}")
    p(f"  {'C3 Baseline (3 rules)':<30} {'—':>8} {'~67%':>8} {'13816.28s':>12}")
    p(f"  {'C5-base (no topology)':<30} {cv_base*100:>7.1f}% {ix_base*100:>7.1f}% "
      f"{pen_base:>11.2f}s")
    p(f"  {'C5-full (with topology)':<30} {cv_full*100:>7.1f}% {ix_full*100:>7.1f}% "
      f"{pen_full:>11.2f}s")
    p()
    gain_acc = (cv_full - cv_base) * 100
    gain_pen = pen_base - pen_full
    p(f"  Topology feature gain:")
    p(f"    CV accuracy:   {gain_acc:+.1f}pp")
    p(f"    Penalty delta: {gain_pen:+.2f}s  "
      f"({'C5-full better' if gain_pen > 0 else 'C5-base better'})")
    p()
    p("  Interpretation:")
    p("  C6 topology features (dc_max, star_score, fkfk_clique_density) add")
    p(f"  {gain_acc:+.1f}pp accuracy and save {gain_pen:+.2f}s in total penalty.")
    p("=" * 60)

    with open(OUT_TXT, 'w') as f:
        f.write('\n'.join(lines))
    print(f"\nSaved: {OUT_TXT}")


if __name__ == '__main__':
    main()
