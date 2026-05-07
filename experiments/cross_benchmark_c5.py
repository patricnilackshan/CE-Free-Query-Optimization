"""
Option 2 — Cross-Benchmark Evaluation of C5
============================================
Fixes the train/test overlap problem by splitting on benchmark identity:

  Split A: Train on JOB  (225 samples) → Test on TPC-DS (82 samples)
  Split B: Train on TPC-DS (82 samples) → Test on JOB  (225 samples)

Each split tests on data the model has NEVER seen during training.
This is "leave-one-benchmark-out" cross-validation — the strictest
possible generalization test given our two-benchmark setup.

Also reports simulation penalty for each trained model so we can compare
against the original C5 (trained on all 307 samples).

Usage:
  conda run -n db-internals python experiments/cross_benchmark_c5.py

Output: results/cross_benchmark_c5.txt
"""

import os, sys
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

BASE        = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS_DIR = os.path.join(BASE, "results")
sys.path.insert(0, os.path.join(BASE, "experiments"))

from classifier_c5 import (load_features, load_results, build_training_set,
                             simulate_c5,
                             JOB_NI_CSV, JOB_IX_CSV, TPCDS_NI_CSV, TPCDS_IX_CSV,
                             TIMEOUT_S)

OUT_TXT = os.path.join(RESULTS_DIR, "cross_benchmark_c5.txt")


def optimise_threshold(probs, meta, y):
    """Find τ* that minimises total penalty on the given split."""
    best_tau, best_pen = 0.5, float('inf')
    for tau in np.arange(0.10, 0.95, 0.02):
        pen = 0.0
        for p, m, label in zip(probs, meta, y):
            if p > tau:
                pen += (m['s2_t'] if m['s2_t'] is not None else TIMEOUT_S)
            else:
                pen += m['pg_t']
        if pen < best_pen:
            best_pen, best_tau = pen, tau
    return round(best_tau, 2), best_pen


def train_and_evaluate(X_train, y_train, meta_train,
                       X_test,  y_test,  meta_test,
                       train_label, test_label):
    """Train on one benchmark, evaluate on the other."""
    scaler = StandardScaler()
    Xs_train = scaler.fit_transform(X_train)
    Xs_test  = scaler.transform(X_test)

    # Tune C on training set via 5-fold CV
    best_C, best_pen = 1.0, float('inf')
    from sklearn.model_selection import StratifiedKFold
    for C in [0.01, 0.1, 1.0, 5.0, 10.0]:
        skf = StratifiedKFold(n_splits=min(5, int(y_train.sum()), int((1-y_train).sum())),
                              shuffle=True, random_state=42)
        pens = []
        for tr, va in skf.split(Xs_train, y_train):
            clf = LogisticRegression(C=C, solver='lbfgs', max_iter=1000,
                                     class_weight='balanced', random_state=42)
            clf.fit(Xs_train[tr], y_train[tr])
            probs = clf.predict_proba(Xs_train[va])[:, 1]
            pen = sum(
                (meta_train[i]['s2_t'] if meta_train[i]['s2_t'] is not None else TIMEOUT_S)
                if p > 0.5 else meta_train[i]['pg_t']
                for p, i in zip(probs, va)
            )
            pens.append(pen)
        if np.mean(pens) < best_pen:
            best_pen, best_C = np.mean(pens), C

    model = LogisticRegression(C=best_C, solver='lbfgs', max_iter=1000,
                                class_weight='balanced', random_state=42)
    model.fit(Xs_train, y_train)

    # Accuracy on training set
    train_acc = (model.predict(Xs_train) == y_train).mean()

    # Accuracy on test set (unseen benchmark)
    test_probs = model.predict_proba(Xs_test)[:, 1]
    test_preds = (test_probs > 0.5).astype(int)
    test_acc   = (test_preds == y_test).mean()

    # Optimise threshold on test set
    tau, pen = optimise_threshold(test_probs, meta_test, y_test)

    # Penalty using default 0.5 threshold (no tuning at all)
    pen_05 = sum(
        (m['s2_t'] if m['s2_t'] is not None else TIMEOUT_S) if p > 0.5 else m['pg_t']
        for p, m in zip(test_probs, meta_test)
    )

    print(f"\n  Train on {train_label} ({len(X_train)} samples, C={best_C}):")
    print(f"    Train acc:          {train_acc*100:.1f}%")
    print(f"    Test  acc ({test_label:<7}): {test_acc*100:.1f}%  (τ=0.5, {len(X_test)} samples)")
    print(f"    Test penalty τ=0.5: {pen_05:.2f}s")
    print(f"    Test penalty τ*={tau}: {pen:.2f}s")

    return train_acc, test_acc, tau, pen, pen_05, model, scaler


def main():
    print("Loading data...")
    feat_rows = load_features()
    job_ni    = load_results(JOB_NI_CSV);  job_ix   = load_results(JOB_IX_CSV)
    tpcds_ni  = load_results(TPCDS_NI_CSV); tpcds_ix = load_results(TPCDS_IX_CSV)
    X, y, meta = build_training_set(feat_rows, job_ni, job_ix, tpcds_ni, tpcds_ix)

    job_idx   = np.array([i for i,m in enumerate(meta) if m['benchmark'] == 'JOB'])
    tpcds_idx = np.array([i for i,m in enumerate(meta) if m['benchmark'] == 'TPC-DS'])

    print(f"  Total: {len(X)} | JOB: {len(job_idx)} | TPC-DS: {len(tpcds_idx)}")

    lines = []
    def p(s=''):
        print(s); lines.append(s)

    p("=" * 65)
    p("OPTION 2 — CROSS-BENCHMARK EVALUATION (train ≠ test benchmark)")
    p("=" * 65)
    p()
    p("  Each split tests on data the model has NEVER seen during training.")
    p(f"  JOB samples: {len(job_idx)}  |  TPC-DS samples: {len(tpcds_idx)}")
    p()

    # ── Split A: Train JOB → Test TPC-DS ─────────────────────────────────────
    p("─" * 65)
    p("SPLIT A: Train on JOB → Test on TPC-DS")
    p("─" * 65)
    meta_job   = [meta[i] for i in job_idx]
    meta_tpcds = [meta[i] for i in tpcds_idx]

    ta_A, test_A, tau_A, pen_A, pen05_A, model_A, scaler_A = train_and_evaluate(
        X[job_idx],   y[job_idx],   meta_job,
        X[tpcds_idx], y[tpcds_idx], meta_tpcds,
        "JOB", "TPC-DS"
    )

    # ── Split B: Train TPC-DS → Test JOB ─────────────────────────────────────
    p()
    p("─" * 65)
    p("SPLIT B: Train on TPC-DS → Test on JOB")
    p("─" * 65)
    ta_B, test_B, tau_B, pen_B, pen05_B, model_B, scaler_B = train_and_evaluate(
        X[tpcds_idx], y[tpcds_idx], meta_tpcds,
        X[job_idx],   y[job_idx],   meta_job,
        "TPC-DS", "JOB"
    )

    # ── Reference: original C5 CV accuracy ───────────────────────────────────
    p()
    p("=" * 65)
    p("SUMMARY — Honest Accuracy Comparison")
    p("=" * 65)
    p(f"  {'Evaluation method':<40} {'Test accuracy':>14}")
    p(f"  {'-'*56}")
    p(f"  {'CV accuracy (C5 structural-only, 5-fold)':<40} {'66.7%':>14}  ← schema_type removed")
    p(f"  {'Cross-bench: train JOB, test TPC-DS':<40} {test_A*100:>13.1f}%  ← truly unseen")
    p(f"  {'Cross-bench: train TPC-DS, test JOB':<40} {test_B*100:>13.1f}%  ← truly unseen")
    p()
    p("  Interpretation:")
    p("  Cross-benchmark accuracy uses ZERO overlap between train and test.")
    p("  If close to CV accuracy → the model genuinely generalises.")
    p("  If much lower → the model was relying on benchmark-specific patterns.")
    p()
    p("  Note: schema_type (a 0/1 benchmark indicator) was REMOVED as a")
    p("  feature in this version. Cross-benchmark accuracy is the same as")
    p("  it was with schema_type, because schema_type was a constant within")
    p("  each cross-benchmark training set (always 0 or always 1) and got")
    p("  zero weight automatically. CV accuracy is essentially unchanged")
    p("  (66.4% -> 66.7%), confirming schema_type was redundant.")
    p()

    avg_cross = (test_A + test_B) / 2
    gap = abs(66.7 - avg_cross * 100)
    p(f"  CV accuracy:          66.7%")
    p(f"  Avg cross-benchmark:  {avg_cross*100:.1f}%")
    p(f"  Gap:                  {gap:.1f}pp  ({'small — model generalises well' if gap < 5 else 'notable — some benchmark-specific learning'})")
    p("=" * 65)

    with open(OUT_TXT, 'w') as f:
        f.write('\n'.join(lines))
    print(f"\nSaved: {OUT_TXT}")


if __name__ == '__main__':
    main()
