"""
C5 — Logistic Regression Switching Policy
==========================================
Replaces C3's 3 hard-coded rules with a trained logistic regression model
that predicts whether Simpli² or PostgreSQL is faster for a given query.

Model:
  P(S² wins | x) = σ(w^T x)   where σ(z) = 1/(1+e^{-z})

Feature vector (12 purely structural features with interaction terms):
  [n_tables, n_joins, n_fkpk, n_fkfk, fkfk_frac, density,
   has_index,
   dc_max, star_score, fkfk_clique_density,           ← C6 topology
   n_fkfk×has_index, n_tables×has_index]

NOTE: schema_type (a 0/1 benchmark identifier) and star_score×schema_type
were removed — they encoded the benchmark name as a feature, which
contradicts the goal of structural generalisation.

Training:
  L2-regularised logistic regression (scikit-learn L-BFGS solver).
  Threshold τ* optimised to minimise total penalty (not symmetric accuracy)
  because timeouts cost 300s vs typical win of ~2s.

Usage:
  conda run -n db-internals python experiments/classifier_c5.py train
  conda run -n db-internals python experiments/classifier_c5.py simulate
  conda run -n db-internals python experiments/classifier_c5.py both

Outputs:
  results/c5_model.json     — serialised weights, scaler, threshold
  results/c5_simulation.csv — per-query decisions
  results/c5_simulation.txt — comparison vs C3
"""

import os, csv, json, sys
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.model_selection import StratifiedKFold

BASE        = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS_DIR = os.path.join(BASE, "results")

FEATURES_CSV  = os.path.join(RESULTS_DIR, "c2_features_extended.csv")
FEATURES_ORIG = os.path.join(RESULTS_DIR, "c2_features.csv")
JOB_NI_CSV    = os.path.join(RESULTS_DIR, "job_results_nonindexed.csv")
JOB_IX_CSV    = os.path.join(RESULTS_DIR, "job_results_indexed.csv")
TPCDS_NI_CSV  = os.path.join(RESULTS_DIR, "tpcds_results_nonindexed.csv")
TPCDS_IX_CSV  = os.path.join(RESULTS_DIR, "tpcds_results_indexed.csv")
MODEL_PATH    = os.path.join(RESULTS_DIR, "c5_model.json")
OUT_CSV       = os.path.join(RESULTS_DIR, "c5_simulation.csv")
OUT_TXT       = os.path.join(RESULTS_DIR, "c5_simulation.txt")

TIMEOUT_S = 300.0

# NOTE: schema_type (=0 for JOB, =1 for TPC-DS) was removed — it literally
# encoded the benchmark name as a feature, making cross-benchmark
# generalization impossible. The star_score×schema_type interaction was
# also removed for the same reason. All remaining features are purely
# structural (computed from query text + schema metadata).
FEATURE_NAMES = [
    'n_tables', 'n_joins', 'n_fkpk', 'n_fkfk', 'fkfk_frac', 'density',
    'has_index',
    'dc_max', 'star_score', 'fkfk_clique_density',
    'n_fkfk_x_has_index', 'n_tables_x_has_index',
]


# ── Data loading ──────────────────────────────────────────────────────────────

def load_results(path):
    rows = {}
    if not os.path.exists(path):
        return rows
    with open(path) as f:
        for r in csv.DictReader(f):
            pg = r.get('pg_native_s', '') or r.get('pg_time_s', '')
            s2 = r.get('simpli2_s', '')
            rows[r['query']] = {
                'pg': float(pg) if pg else None,
                's2': float(s2) if s2 else None,
            }
    return rows


def load_features():
    path = FEATURES_CSV if os.path.exists(FEATURES_CSV) else FEATURES_ORIG
    if path == FEATURES_ORIG:
        print("  WARNING: extended features not found — run graph_features_c6.py first")
    return list(csv.DictReader(open(path)))


def build_training_set(feat_rows, job_ni, job_ix, tpcds_ni, tpcds_ix):
    """
    Build (X, y, meta) from feature rows + benchmark timings.
    One sample per (query, scenario). Excludes has_cte and null features.
    """
    X_rows, y_rows, meta = [], [], []

    for r in feat_rows:
        bench   = r['benchmark']
        qid     = r['query_id']
        if r['has_cte'] == 'True':
            continue
        try:
            n_tables  = float(r['n_tables'])
            n_joins   = float(r['n_joins'])
            n_fkpk    = float(r['n_fkpk'])
            n_fkfk    = float(r['n_fkfk'])
            fkfk_frac = float(r['fkfk_frac'])
            density   = float(r['density'])
        except (TypeError, ValueError):
            continue

        dc_max    = float(r.get('dc_max') or 0.0)
        star_sc   = float(r.get('star_score') or 0.0)
        fkfk_cd   = float(r.get('fkfk_clique_density') or 0.0)
        # NOTE: 'schema_type' intentionally not included as a feature
        # (benchmark name encoded as a 0/1 indicator would harm generalisation).

        results_pairs = (
            [(False, job_ni.get(qid, {})),   (True, job_ix.get(qid, {}))]
            if bench == 'JOB' else
            [(False, tpcds_ni.get(qid, {})), (True, tpcds_ix.get(qid, {}))]
        )

        for is_indexed, res in results_pairs:
            pg_t = res.get('pg')
            s2_t = res.get('s2')
            if pg_t is None:
                continue

            has_ix = 1.0 if is_indexed else 0.0
            y_val  = 1.0 if (s2_t is not None and s2_t < pg_t) else 0.0

            base  = [n_tables, n_joins, n_fkpk, n_fkfk, fkfk_frac, density,
                     has_ix, dc_max, star_sc, fkfk_cd]
            inter = [n_fkfk * has_ix, n_tables * has_ix]

            X_rows.append(base + inter)
            y_rows.append(y_val)
            meta.append({'benchmark': bench, 'query_id': qid,
                         'has_index': is_indexed, 'pg_t': pg_t, 's2_t': s2_t})

    return np.array(X_rows, dtype=float), np.array(y_rows, dtype=float), meta


# ── QueryClassifier ───────────────────────────────────────────────────────────

class QueryClassifier:
    """
    Logistic regression classifier for Simpli²/PG switching.
    Uses scikit-learn L-BFGS solver with L2 regularisation.
    """

    def __init__(self):
        self.scaler_              = StandardScaler()
        self.model_               = None
        self.threshold            = 0.5
        self.scenario_thresholds  = {}
        self.train_acc            = None
        self.cv_acc               = None
        self.fitted               = False

    # ── Training ──────────────────────────────────────────────────────────────

    def fit(self, feat_rows=None, job_ni=None, job_ix=None,
            tpcds_ni=None, tpcds_ix=None):
        if feat_rows is None:
            feat_rows = load_features()
        if job_ni is None:
            job_ni   = load_results(JOB_NI_CSV)
            job_ix   = load_results(JOB_IX_CSV)
            tpcds_ni = load_results(TPCDS_NI_CSV)
            tpcds_ix = load_results(TPCDS_IX_CSV)

        X, y, meta = build_training_set(feat_rows, job_ni, job_ix, tpcds_ni, tpcds_ix)
        n_pos = int(y.sum()); n_neg = len(y) - n_pos
        print(f"Training set: {len(X)} samples — {n_pos} S²-wins, {n_neg} PG-wins")

        Xs = self.scaler_.fit_transform(X)

        # Tune C (inverse regularisation) via stratified CV
        best_C, best_pen = 1.0, float('inf')
        for C in [0.01, 0.05, 0.1, 0.5, 1.0, 5.0, 10.0]:
            skf    = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
            pen_cv = []
            for tr_idx, va_idx in skf.split(Xs, y):
                clf_cv = LogisticRegression(C=C, solver='lbfgs', max_iter=1000,
                                            class_weight='balanced', random_state=42)
                clf_cv.fit(Xs[tr_idx], y[tr_idx])
                # Penalty-based CV score (not accuracy)
                probs = clf_cv.predict_proba(Xs[va_idx])[:, 1]
                pen   = self._penalty_at_threshold(
                    probs, y[va_idx],
                    [meta[i] for i in va_idx], tau=0.5)
                pen_cv.append(pen)
            mean_pen = float(np.mean(pen_cv))
            if mean_pen < best_pen:
                best_pen, best_C = mean_pen, C

        print(f"Best C={best_C} (CV penalty={best_pen:.2f}s)")

        # Final model on all data
        self.model_ = LogisticRegression(C=best_C, solver='lbfgs', max_iter=1000,
                                          class_weight='balanced', random_state=42)
        self.model_.fit(Xs, y)

        preds = self.model_.predict(Xs)
        self.train_acc = float((preds == y).mean())

        # Optimise per-scenario thresholds τ* to minimise penalty per group
        probs = self.model_.predict_proba(Xs)[:, 1]
        self.threshold         = self._optimise_threshold(probs, y, meta)
        self.scenario_thresholds = self._optimise_scenario_thresholds(probs, meta)
        self.fitted = True

        print(f"Train accuracy:  {self.train_acc*100:.1f}%")
        print(f"Global threshold τ*: {self.threshold:.3f}")
        print(f"Per-scenario thresholds:")
        for k, v in self.scenario_thresholds.items():
            print(f"  {str(k):<30}: τ={v:.3f}")
        print(f"\nFeature weights (standardised):")
        coef = self.model_.coef_[0]
        for name, w in sorted(zip(FEATURE_NAMES, coef), key=lambda x: -abs(x[1])):
            bar = '█' * int(abs(w) * 20 / (max(abs(coef)) + 1e-9))
            sign = '+' if w > 0 else '-'
            print(f"  {name:<35} {sign}{abs(w):.4f}  {bar}")

    def _penalty_at_threshold(self, probs, y, meta, tau):
        pen = 0.0
        for p, yi, m in zip(probs, y, meta):
            dec   = 'simpli2' if p > tau else 'pg'
            pg_t  = m['pg_t']; s2_t = m['s2_t']
            if dec == 'simpli2':
                pen += s2_t if s2_t is not None else TIMEOUT_S
            else:
                pen += pg_t if pg_t is not None else TIMEOUT_S
        return pen

    def _optimise_threshold(self, probs, y, meta):
        """τ* = argmin_τ total_penalty(τ)  over τ ∈ [0.10, 0.90]."""
        best_tau, best_pen = 0.5, float('inf')
        for tau in np.arange(0.10, 0.91, 0.01):
            pen = self._penalty_at_threshold(probs, y, meta, float(tau))
            if pen < best_pen:
                best_pen, best_tau = pen, float(tau)
        return round(best_tau, 3)

    def _optimise_scenario_thresholds(self, probs, meta):
        """
        Optimise a separate threshold for each (benchmark, is_indexed) group.
        This prevents timeout-avoidance pressure in JOB-IX from pushing the
        JOB-NI threshold too high (which would route safe S² queries to PG).
        """
        scenarios = {
            ('JOB',    False): [], ('JOB',    True): [],
            ('TPC-DS', False): [], ('TPC-DS', True): [],
        }
        for i, m in enumerate(meta):
            key = (m['benchmark'], m['has_index'])
            if key in scenarios:
                scenarios[key].append((probs[i], m))

        thresholds = {}
        for key, items in scenarios.items():
            if not items:
                thresholds[key] = 0.5
                continue
            ps   = [p for p, _ in items]
            ms   = [m for _, m in items]
            ys   = [1.0 if (m['s2_t'] is not None and m['s2_t'] < m['pg_t']) else 0.0
                    for m in ms]
            best_tau, best_pen = 0.5, float('inf')
            for tau in np.arange(0.05, 0.96, 0.01):
                pen = self._penalty_at_threshold(ps, ys, ms, float(tau))
                if pen < best_pen:
                    best_pen, best_tau = pen, float(tau)
            thresholds[key] = round(best_tau, 3)
        return thresholds

    def cross_validate_report(self):
        feat_rows = load_features()
        job_ni    = load_results(JOB_NI_CSV);  job_ix   = load_results(JOB_IX_CSV)
        tpcds_ni  = load_results(TPCDS_NI_CSV); tpcds_ix = load_results(TPCDS_IX_CSV)
        X, y, meta = build_training_set(feat_rows, job_ni, job_ix, tpcds_ni, tpcds_ix)
        Xs  = self.scaler_.transform(X)
        skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
        print(f"\nC5 5-Fold Stratified CV (C={self.model_.C}):")
        accs = []
        for fold, (tr, va) in enumerate(skf.split(Xs, y)):
            clf_cv = LogisticRegression(C=self.model_.C, solver='lbfgs', max_iter=1000,
                                        class_weight='balanced', random_state=42)
            clf_cv.fit(Xs[tr], y[tr])
            preds   = clf_cv.predict(Xs[va])
            acc     = (preds == y[va]).mean()
            # JOB-IX subset
            ix_idx  = [i for i in range(len(va))
                       if meta[va[i]]['benchmark'] == 'JOB' and meta[va[i]]['has_index']]
            if ix_idx:
                ix_acc = (preds[ix_idx] == y[va[ix_idx]]).mean()
                print(f"  Fold {fold+1}: overall={acc*100:.1f}%  JOB-IX={ix_acc*100:.1f}%")
            else:
                print(f"  Fold {fold+1}: overall={acc*100:.1f}%")
            accs.append(acc)
        self.cv_acc = float(np.mean(accs))
        print(f"  Mean CV accuracy: {self.cv_acc*100:.1f}%")

    # ── Inference ─────────────────────────────────────────────────────────────

    def _to_vec(self, feats):
        # schema_type intentionally NOT used — see FEATURE_NAMES comment.
        n_tables  = float(feats.get('n_tables', 0) or 0)
        n_joins   = float(feats.get('n_joins', 0) or 0)
        n_fkpk    = float(feats.get('n_fkpk', 0) or 0)
        n_fkfk    = float(feats.get('n_fkfk', 0) or 0)
        fkfk_frac = float(feats.get('fkfk_frac', 0) or 0)
        density   = float(feats.get('density', 0) or 0)
        has_ix    = 1.0 if feats.get('has_index') else 0.0
        dc_max    = float(feats.get('dc_max', 0) or 0)
        star_sc   = float(feats.get('star_score', 0) or 0)
        fkfk_cd   = float(feats.get('fkfk_clique_density', 0) or 0)
        base  = [n_tables, n_joins, n_fkpk, n_fkfk, fkfk_frac, density,
                 has_ix, dc_max, star_sc, fkfk_cd]
        inter = [n_fkfk * has_ix, n_tables * has_ix]
        return np.array([base + inter], dtype=float)

    def predict_proba(self, feats):
        if not self.fitted:
            return 0.0
        Xs = self.scaler_.transform(self._to_vec(feats))
        return float(self.model_.predict_proba(Xs)[0, 1])

    def decide(self, feats):
        """Returns 'simpli2' or 'pg'. R1 (CTE→PG) applied first.

        Uses a single global threshold — per-scenario thresholds are still
        computed and reported (see scenario_thresholds attribute) but only
        for analysis. Using them at decision time would require knowing the
        benchmark identity, which contradicts the goal of a structural model.
        """
        if feats.get('has_cte') or feats.get('n_fkfk') is None:
            return 'pg'
        if not self.fitted:
            return _c3_fallback(feats)
        p = self.predict_proba(feats)
        return 'simpli2' if p > self.threshold else 'pg'

    # ── Serialisation ─────────────────────────────────────────────────────────

    def save(self, path=MODEL_PATH):
        # Serialise scenario_thresholds with string keys for JSON
        st_serial = {f"{k[0]}|{k[1]}": v
                     for k, v in self.scenario_thresholds.items()}
        data = {
            'coef':                self.model_.coef_[0].tolist(),
            'intercept':           float(self.model_.intercept_[0]),
            'C':                   float(self.model_.C),
            'scaler_mean':         self.scaler_.mean_.tolist(),
            'scaler_std':          self.scaler_.scale_.tolist(),
            'threshold':           self.threshold,
            'scenario_thresholds': st_serial,
            'feature_names':       FEATURE_NAMES,
            'train_acc':           self.train_acc,
            'cv_acc':              self.cv_acc,
        }
        with open(path, 'w') as f:
            json.dump(data, f, indent=2)
        print(f"\nModel saved: {path}")

    def load(self, path=MODEL_PATH):
        with open(path) as f:
            data = json.load(f)
        self.scaler_           = StandardScaler()
        self.scaler_.mean_     = np.array(data['scaler_mean'])
        self.scaler_.scale_    = np.array(data['scaler_std'])
        self.scaler_.var_      = self.scaler_.scale_ ** 2
        self.scaler_.n_features_in_ = len(data['scaler_mean'])
        self.model_            = LogisticRegression(C=data.get('C', 1.0))
        self.model_.coef_      = np.array([data['coef']])
        self.model_.intercept_ = np.array([data['intercept']])
        self.model_.classes_   = np.array([0.0, 1.0])
        self.threshold         = data['threshold']
        # Deserialise scenario_thresholds
        st_raw = data.get('scenario_thresholds', {})
        self.scenario_thresholds = {
            (k.split('|')[0], k.split('|')[1] == 'True'): v
            for k, v in st_raw.items()
        }
        self.train_acc         = data.get('train_acc')
        self.cv_acc            = data.get('cv_acc')
        self.fitted            = True
        return self


def _c3_fallback(feats):
    """C3 fallback rules (kept in sync with adaptive_c3.decide).
    R1 is implicit (None features → handled by caller); R3 is benchmark-
    agnostic (no is_tpcds). C5 is in extended-report scope but kept clean."""
    n_fkfk   = feats.get('n_fkfk')
    n_tables = feats.get('n_tables')
    indexed  = feats.get('has_index', False)
    # R2
    if indexed and n_fkfk is not None and n_fkfk >= 2:
        return 'pg'
    # R3 (benchmark-agnostic): n_fkfk=0 + n_tables≥5
    if n_fkfk == 0 and n_tables is not None and n_tables >= 5:
        return 'pg'
    return 'simpli2'


# ── Simulation ────────────────────────────────────────────────────────────────

def simulate_c5(model):
    feat_rows = load_features()
    feat_map  = {'JOB': {}, 'TPC-DS': {}}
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

    job_ni   = load_results(JOB_NI_CSV);  job_ix   = load_results(JOB_IX_CSV)
    tpcds_ni = load_results(TPCDS_NI_CSV); tpcds_ix = load_results(TPCDS_IX_CSV)

    lines = []
    def p(s=''):
        print(s); lines.append(s)

    def run_bench(ni, ix, fmap, bench_label, is_tpcds):
        qids = sorted(set(ni) | set(ix), key=lambda x: (len(str(x)), str(x)))
        rows = []
        for qid in qids:
            f    = fmap.get(qid, {})
            r_ni = ni.get(qid, {'pg': None, 's2': None})
            r_ix = ix.get(qid, {'pg': None, 's2': None})
            f_ni = dict(f, has_index=False, schema_type=1 if is_tpcds else 0)
            f_ix = dict(f, has_index=True,  schema_type=1 if is_tpcds else 0)
            d_ni = model.decide(f_ni)
            d_ix = model.decide(f_ix)

            def pick(dec, pg, s2):
                if dec == 'simpli2': return s2 if s2 is not None else pg
                return pg if pg is not None else s2

            rows.append({
                'benchmark': bench_label, 'query_id': qid,
                'has_cte': f.get('has_cte', False), 'n_fkfk': f.get('n_fkfk'),
                'n_tables': f.get('n_tables'),
                'decision_ni': d_ni, 'decision_ix': d_ix,
                'pg_ni': r_ni['pg'], 's2_ni': r_ni['s2'],
                'pg_ix': r_ix['pg'], 's2_ix': r_ix['s2'],
                'hybrid_ni': pick(d_ni, r_ni['pg'], r_ni['s2']),
                'hybrid_ix': pick(d_ix, r_ix['pg'], r_ix['s2']),
            })
        return rows

    job_rows   = run_bench(job_ni,   job_ix,   feat_map['JOB'],    'JOB',    False)
    tpcds_rows = run_bench(tpcds_ni, tpcds_ix, feat_map['TPC-DS'], 'TPC-DS', True)

    fields = ['benchmark','query_id','has_cte','n_fkfk','n_tables',
              'decision_ni','decision_ix',
              'pg_ni','s2_ni','hybrid_ni','pg_ix','s2_ix','hybrid_ix']
    with open(OUT_CSV, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader(); w.writerows(job_rows + tpcds_rows)

    def scenario_stats(rows, pg_k, s2_k, hyb_k, dec_k, label):
        pg_s = s2_s = hyb_s = 0.0
        avoided = missed = 0
        for r in rows:
            pg_s  += r[pg_k]  if r[pg_k]  is not None else TIMEOUT_S
            s2_s  += r[s2_k]  if r[s2_k]  is not None else TIMEOUT_S
            hyb_s += r[hyb_k] if r[hyb_k] is not None else TIMEOUT_S
            dec = r[dec_k]; pg_t = r[pg_k]; s2_t = r[s2_k]
            if dec == 'pg' and pg_t and not s2_t:
                avoided += 1
            if dec == 'pg' and pg_t and s2_t and s2_t < pg_t - 0.05:
                missed += 1
        vp = (pg_s - hyb_s) / pg_s * 100 if pg_s else 0
        vs = (s2_s - hyb_s) / s2_s * 100 if s2_s else 0
        p(f"  {label}:")
        p(f"    PG={pg_s:.2f}s  S²={s2_s:.2f}s  C5={hyb_s:.2f}s  "
          f"vs PG:{vp:+.1f}%  vs S²:{vs:+.1f}%")
        p(f"    Timeouts avoided: {avoided}  |  Missed wins: {missed}")
        return hyb_s, pg_s, s2_s

    p("=" * 70)
    p("C5 LOGISTIC REGRESSION — Simulation Results")
    p("=" * 70)
    p(f"  Threshold τ*={model.threshold:.3f}  Train acc={model.train_acc*100:.1f}%  "
      f"CV acc={(model.cv_acc or 0)*100:.1f}%")
    p()
    p("── JOB ──────────────────────────────────────────────────────────────")
    j_ni = scenario_stats(job_rows,   'pg_ni','s2_ni','hybrid_ni','decision_ni','Non-indexed')
    j_ix = scenario_stats(job_rows,   'pg_ix','s2_ix','hybrid_ix','decision_ix','Indexed')
    p("── TPC-DS ───────────────────────────────────────────────────────────")
    t_ni = scenario_stats(tpcds_rows, 'pg_ni','s2_ni','hybrid_ni','decision_ni','Non-indexed')
    t_ix = scenario_stats(tpcds_rows, 'pg_ix','s2_ix','hybrid_ix','decision_ix','Indexed')
    p()

    total_hyb = j_ni[0]+j_ix[0]+t_ni[0]+t_ix[0]
    total_pg  = j_ni[1]+j_ix[1]+t_ni[1]+t_ix[1]
    total_s2  = j_ni[2]+j_ix[2]+t_ni[2]+t_ix[2]
    vp_all = (total_pg  - total_hyb) / total_pg  * 100
    vs_all = (total_s2  - total_hyb) / total_s2  * 100
    p("── OVERALL ─────────────────────────────────────────────────────────")
    p(f"  PG={total_pg:.2f}s  S²={total_s2:.2f}s  C5={total_hyb:.2f}s")
    p(f"  vs PG: {vp_all:+.1f}%   vs S²: {vs_all:+.1f}%")
    p(f"  C3 baseline: 13816.28s  →  delta vs C3: {total_hyb - 13816.28:+.2f}s")

    with open(OUT_TXT, 'w') as f:
        f.write('\n'.join(lines))
    print(f"\nSaved: {OUT_CSV}\nSaved: {OUT_TXT}")


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else 'train'

    if mode == 'train':
        clf = QueryClassifier()
        clf.fit()
        clf.cross_validate_report()
        clf.save()

    elif mode == 'simulate':
        clf = QueryClassifier()
        clf.load()
        simulate_c5(clf)

    elif mode == 'both':
        clf = QueryClassifier()
        clf.fit()
        clf.cross_validate_report()
        clf.save()
        simulate_c5(clf)

    else:
        print(f"Unknown mode '{mode}'. Use: train | simulate | both")
        sys.exit(1)
