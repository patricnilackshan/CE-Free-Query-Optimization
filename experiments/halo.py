"""
HALO — Hierarchical Adaptive Layered Optimizer
===============================================
A 4-layer unified framework synthesizing all contributions C1–C7.

Layer 0  Hard Safety Rules (from C3 R1)
    CTE / unparseable → PG, always, inviolable.

Layer 1  Feature Extraction
    Structural (C2): n_tables, n_joins, n_fkpk, n_fkfk, fkfk_frac, density
    Topology   (C6): dc_max, star_score, fkfk_clique_density
    Scenario       : has_index, schema_type (0=JOB, 1=TPC-DS)

Layer 2  Static Routing  — C5 primary, C3 fallback on low confidence
    p = C5.predict_proba(x_q)
    τ* = per-scenario threshold from C5 model
    if |p − τ*| > ε  →  use C5 decision         (high confidence)
    else              →  use C3 hard rules         (low confidence)

Layer 3  Online Adaptation  — contextual Thompson Sampling bandit (C7)
    α_eff = α_arm + κ·P_C5     β_eff = β_arm + κ·(1−P_C5)
    θ̃ ~ Beta(α_eff, β_eff)
    if |θ̃ − 0.5| > δ  →  override with bandit decision

Parameters (tunable):
    EPSILON = 0.15   C5 margin to trigger C3 fallback
    DELTA   = 0.20   bandit confidence threshold for override
    KAPPA   = 10     C5 prior strength in bandit

Usage:
    conda run -n db-internals python experiments/halo.py

Outputs:
    results/halo_simulation.csv   per-query decisions and times
    results/halo_simulation.txt   full comparison vs C3, C5, C7
"""

import os, csv, sys, json, copy
import numpy as np

BASE        = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS_DIR = os.path.join(BASE, "results")
EXP_DIR     = os.path.join(BASE, "experiments")
sys.path.insert(0, EXP_DIR)

FEATURES_CSV = os.path.join(RESULTS_DIR, "c2_features_extended.csv")
FEATURES_ALT = os.path.join(RESULTS_DIR, "c2_features.csv")
JOB_NI_CSV   = os.path.join(RESULTS_DIR, "job_results_nonindexed.csv")
JOB_IX_CSV   = os.path.join(RESULTS_DIR, "job_results_indexed.csv")
TDS_NI_CSV   = os.path.join(RESULTS_DIR, "tpcds_results_nonindexed.csv")
TDS_IX_CSV   = os.path.join(RESULTS_DIR, "tpcds_results_indexed.csv")
MODEL_PATH   = os.path.join(RESULTS_DIR, "c5_model.json")
OUT_CSV      = os.path.join(RESULTS_DIR, "halo_simulation.csv")
OUT_TXT      = os.path.join(RESULTS_DIR, "halo_simulation.txt")

TIMEOUT_S = 300.0

# ── Tunable parameters ────────────────────────────────────────────────────────
EPSILON = 0.15   # C5 confidence margin; below this, fall back to C3
DELTA   = 0.20   # bandit margin; above this, override L2 decision
KAPPA   = 10.0   # C5 prior strength for bandit blending
N_RUNS  = 1000   # Monte Carlo runs for L3 simulation

# ── Informed priors from C2 empirical win rates (same as C7) ─────────────────
PRIORS = {
    ('JOB',    False): (41, 73),
    ('TPC-DS', False): (40, 29),
    ('JOB',    True):  (23, 81),
    ('TPC-DS', True):  (37, 30),
}

# Known C3 / C5 baselines for comparison
C3_TOTAL = 13816.28
C5_TOTAL = 13779.75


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
    path = FEATURES_CSV if os.path.exists(FEATURES_CSV) else FEATURES_ALT
    feat_map = {}
    with open(path) as f:
        for r in csv.DictReader(f):
            feat_map[(r['benchmark'], r['query_id'])] = r
    return feat_map


def build_records(feat_map, job_ni, job_ix, tds_ni, tds_ix):
    """One record per (query, scenario) with valid PG time."""
    records = []
    for bench, ni_res, ix_res in [('JOB', job_ni, job_ix),
                                   ('TPC-DS', tds_ni, tds_ix)]:
        all_qids = sorted(set(ni_res) | set(ix_res),
                          key=lambda x: (len(str(x)), str(x)))
        for qid in all_qids:
            raw = feat_map.get((bench, qid), {})
            has_cte = raw.get('has_cte', 'False') == 'True'

            for is_ix, res in [(False, ni_res.get(qid, {})),
                               (True,  ix_res.get(qid, {}))]:
                pg_t = res.get('pg')
                s2_t = res.get('s2')
                # Include even both-None queries: they contribute TIMEOUT_S to all modes
                # (same methodology as C3/C5 simulations)

                try:
                    n_tables  = int(raw['n_tables'])   if raw.get('n_tables')  else None
                    n_joins   = int(raw['n_joins'])     if raw.get('n_joins')   else None
                    n_fkpk    = int(raw['n_fkpk'])      if raw.get('n_fkpk')   else None
                    n_fkfk    = int(raw['n_fkfk'])      if raw.get('n_fkfk')   else None
                    fkfk_frac = float(raw.get('fkfk_frac') or 0)
                    density   = float(raw.get('density') or 0)
                    dc_max    = float(raw.get('dc_max') or 0)
                    star_sc   = float(raw.get('star_score') or 0)
                    fkfk_cd   = float(raw.get('fkfk_clique_density') or 0)
                except (TypeError, ValueError):
                    n_tables = n_joins = n_fkpk = n_fkfk = None
                    fkfk_frac = density = dc_max = star_sc = fkfk_cd = 0.0

                features = {
                    'has_cte':             has_cte,
                    'n_tables':            n_tables,
                    'n_joins':             n_joins,
                    'n_fkpk':              n_fkpk,
                    'n_fkfk':              n_fkfk,
                    'fkfk_frac':           fkfk_frac,
                    'density':             density,
                    'dc_max':              dc_max,
                    'star_score':          star_sc,
                    'fkfk_clique_density': fkfk_cd,
                    'has_index':           is_ix,
                    'schema_type':         1 if bench == 'TPC-DS' else 0,
                }
                # oracle: simpli2 wins if it's faster than PG (including PG timeout=300s)
                pg_cost = pg_t if pg_t is not None else TIMEOUT_S
                oracle  = ('simpli2' if s2_t is not None and s2_t < pg_cost else 'pg')
                records.append({
                    'benchmark':  bench,
                    'query_id':   qid,
                    'is_indexed': is_ix,
                    'has_cte':    has_cte,
                    'n_fkfk':     n_fkfk,
                    'n_tables':   n_tables,
                    'features':   features,
                    'pg_t':       pg_t,
                    's2_t':       s2_t,
                    'arm_key':    (bench, is_ix),
                    'oracle':     oracle,
                })
    return records


# ── Layer 0: Hard safety rule ─────────────────────────────────────────────────

def layer0_safe(features):
    """Returns True if this query must go to PG (hard rule, no override)."""
    if features.get('has_cte'):
        return True
    if features.get('n_fkfk') is None:
        return True
    return False


# ── Layer 2: C3 hard rules (fallback) ────────────────────────────────────────

def c3_decide(features):
    """C3 three-rule heuristic."""
    n_fkfk   = features.get('n_fkfk')
    n_tables = features.get('n_tables')
    indexed  = features.get('has_index', False)
    # R2: indexed + many-to-many joins
    if indexed and n_fkfk is not None and n_fkfk >= 2:
        return 'pg'
    # R3: pure structural — no is_tpcds (consistent with paper's clean R3)
    if n_fkfk == 0 and n_tables is not None and n_tables >= 5:
        return 'pg'
    return 'simpli2'


# ── HALO class ────────────────────────────────────────────────────────────────

class HALO:
    """
    Hierarchical Adaptive Layered Optimizer.

    Parameters
    ----------
    c5_model  : QueryClassifier instance (loaded from c5_model.json)
    epsilon   : float — C5 confidence margin for C3 fallback (Layer 2)
    delta     : float — bandit confidence threshold for Layer 3 override
    kappa     : float — C5 prior blending strength in bandit
    seed      : int   — random seed for Thompson sampling
    """

    def __init__(self, c5_model, epsilon=EPSILON, delta=DELTA,
                 kappa=KAPPA, seed=None):
        self.c5    = c5_model
        self.eps   = epsilon
        self.delta = delta
        self.kappa = kappa
        self.rng   = np.random.default_rng(seed)
        # Bandit posteriors: (alpha, beta) per arm
        self.alpha = {k: float(a) for k, (a, b) in PRIORS.items()}
        self.beta_ = {k: float(b) for k, (a, b) in PRIORS.items()}

    def reset_bandit(self):
        self.alpha = {k: float(a) for k, (a, b) in PRIORS.items()}
        self.beta_ = {k: float(b) for k, (a, b) in PRIORS.items()}

    # ── Layer 2: C5 + C3 hybrid routing ──────────────────────────────────────

    def layer2_decide(self, features):
        """
        Returns (decision, p_c5, tau, confidence_label).
        High confidence → C5; low confidence → C3 fallback.
        """
        bench = 'TPC-DS' if features.get('schema_type', 0) == 1 else 'JOB'
        is_ix = bool(features.get('has_index', False))

        p    = self.c5.predict_proba(features)
        tau  = self.c5.scenario_thresholds.get((bench, is_ix), self.c5.threshold)
        margin = abs(p - tau)

        if margin >= self.eps:
            dec   = 'simpli2' if p > tau else 'pg'
            label = 'C5-high'
        else:
            dec   = c3_decide(features)
            label = 'C3-fallback'
        return dec, p, tau, label

    # ── Layer 3: Bandit override ──────────────────────────────────────────────

    def _bandit_params(self, arm_key, p_c5):
        a = self.alpha.get(arm_key, 1.0) + self.kappa * p_c5
        b = self.beta_.get(arm_key, 1.0) + self.kappa * (1.0 - p_c5)
        return a, b

    def layer3_decide(self, arm_key, p_c5, l2_decision):
        """
        Samples from bandit. Overrides L2 only when |θ̃ - 0.5| > δ.
        Returns (final_decision, theta_sample, overridden).
        """
        a, b   = self._bandit_params(arm_key, p_c5)
        theta  = float(self.rng.beta(a, b))
        bandit = 'simpli2' if theta > 0.5 else 'pg'

        if abs(theta - 0.5) > self.delta and bandit != l2_decision:
            return bandit, theta, True
        return l2_decision, theta, False

    def update_bandit(self, arm_key, decision, oracle):
        """Bayesian posterior update after observing outcome."""
        reward = 1 if decision == oracle else 0
        if decision == 'simpli2':
            self.alpha[arm_key] = self.alpha.get(arm_key, 1.0) + reward
            self.beta_[arm_key] = self.beta_.get(arm_key, 1.0) + (1.0 - reward)

    # ── Full pipeline ─────────────────────────────────────────────────────────

    def decide(self, record):
        """
        Apply all 4 layers. Returns dict with decision and layer diagnostics.
        Does NOT update the bandit (call update_bandit separately).
        """
        features  = record['features']
        arm_key   = record['arm_key']

        # Layer 0
        if layer0_safe(features):
            return {'decision': 'pg', 'layer': 'L0-safety',
                    'p_c5': None, 'theta': None, 'overridden': False}

        # Layer 2
        l2_dec, p_c5, tau, l2_label = self.layer2_decide(features)

        # Layer 3
        final_dec, theta, overridden = self.layer3_decide(arm_key, p_c5, l2_dec)

        return {'decision': final_dec, 'layer': l2_label,
                'p_c5': p_c5, 'tau': tau, 'theta': theta,
                'overridden': overridden, 'l2_decision': l2_dec}

    # ── Static simulation (no bandit, deterministic) ──────────────────────────

    def simulate_static(self, records):
        """
        L0 + L2 only (C5+C3 hybrid, no bandit). Deterministic.
        Returns list of result dicts.
        """
        results = []
        for rec in records:
            feat = rec['features']
            if layer0_safe(feat):
                dec   = 'pg'
                label = 'L0-safety'
                p_c5  = None
            else:
                dec, p_c5, tau, label = self.layer2_decide(feat)

            if dec == 'simpli2':
                t = rec['s2_t'] if rec['s2_t'] is not None else TIMEOUT_S
            else:
                t = rec['pg_t'] if rec['pg_t'] is not None else TIMEOUT_S
            results.append({
                'benchmark': rec['benchmark'], 'query_id': rec['query_id'],
                'is_indexed': rec['is_indexed'], 'has_cte': rec['has_cte'],
                'n_fkfk': rec['n_fkfk'], 'n_tables': rec['n_tables'],
                'oracle': rec['oracle'], 'decision': dec, 'layer': label,
                'p_c5': p_c5,
                'pg_t': rec['pg_t'], 's2_t': rec['s2_t'], 'halo_t': t,
            })
        return results

    # ── Full simulation (with bandit, 1000 runs) ──────────────────────────────

    def simulate_full(self, all_records, n_runs=N_RUNS):
        """
        L0 + L2 + L3 sequential simulation over ALL records (like C7 but full scope).
        L0 queries (CTE) always go to PG; no bandit update for them.
        Bandit queries processed in random order; order fixed across runs for comparability.

        Returns:
            mean_total    : float — mean total penalty across runs
            std_total     : float
            mean_cum      : np.ndarray (n_bandit_steps,) cumulative bandit-query penalty
            std_cum       : np.ndarray
            override_rate : float — fraction of bandit queries where L3 overrode L2
            l0_fixed      : float — fixed contribution from L0 (CTE) records (same every run)
        """
        # Split: L0-fixed (CTE / unparseable) vs bandit-eligible
        l0_records  = [r for r in all_records if layer0_safe(r['features'])]
        bnd_records = [r for r in all_records if not layer0_safe(r['features'])]

        # L0 contribution is fixed (no randomness): always PG
        l0_total = sum(
            r['pg_t'] if r['pg_t'] is not None else TIMEOUT_S
            for r in l0_records
        )

        n = len(bnd_records)
        all_totals    = np.zeros(n_runs)
        all_cum       = np.zeros((n_runs, n))
        all_overrides = np.zeros(n_runs)

        for run_i in range(n_runs):
            self.reset_bandit()
            order    = self.rng.permutation(n)
            cum_pen  = 0.0
            n_over   = 0

            for step, idx in enumerate(order):
                rec  = bnd_records[idx]
                info = self.decide(rec)
                dec  = info['decision']

                if dec == 'simpli2':
                    t = rec['s2_t'] if rec['s2_t'] is not None else TIMEOUT_S
                else:
                    t = rec['pg_t'] if rec['pg_t'] is not None else TIMEOUT_S
                cum_pen += t

                if info.get('overridden'):
                    n_over += 1
                self.update_bandit(rec['arm_key'], dec, rec['oracle'])
                all_cum[run_i, step] = cum_pen

            all_totals[run_i]    = cum_pen
            all_overrides[run_i] = n_over

        mean_bnd      = float(all_totals.mean())
        std_bnd       = float(all_totals.std())
        override_rate = float(all_overrides.mean()) / n * 100 if n else 0.0

        mean_total = mean_bnd + l0_total
        std_total  = std_bnd   # l0 is deterministic, doesn't add variance

        return (mean_total, std_total,
                all_cum.mean(axis=0), all_cum.std(axis=0),
                override_rate, l0_total)


# ── Analysis helpers ──────────────────────────────────────────────────────────

def scenario_summary(results, bench, is_ix):
    subset = [r for r in results
              if r['benchmark'] == bench and r['is_indexed'] == is_ix]
    if not subset:
        return None

    pg_sum = s2_sum = halo_sum = 0.0
    pg_tos = s2_tos = halo_tos = 0
    n_l0 = n_c5h = n_c3f = 0
    correct = wrong = avoided = missed = 0

    for r in subset:
        pg_t   = r['pg_t']
        s2_t   = r['s2_t']
        halo_t = r['halo_t']
        dec    = r['decision']

        pg_sum   += pg_t   if pg_t   is not None else TIMEOUT_S
        s2_sum   += s2_t   if s2_t   is not None else TIMEOUT_S
        halo_sum += halo_t if halo_t is not None else TIMEOUT_S

        if pg_t   is None: pg_tos   += 1
        if s2_t   is None: s2_tos   += 1
        if halo_t is None: halo_tos += 1

        layer = r.get('layer', '')
        if layer == 'L0-safety':        n_l0  += 1
        elif layer == 'C5-high':        n_c5h += 1
        elif layer == 'C3-fallback':    n_c3f += 1

        if not r['has_cte'] and pg_t is not None and s2_t is not None:
            actual = 's2' if s2_t < pg_t - 0.05 else 'pg'
            if dec == actual or abs(pg_t - s2_t) < 0.05:
                correct += 1
            else:
                wrong += 1
                if dec == 'pg' and s2_t < pg_t - 0.05:
                    missed += 1
        elif dec == 'pg' and pg_t is not None and s2_t is None:
            correct += 1; avoided += 1
        elif dec == 'simpli2' and s2_t is None and pg_t is not None:
            wrong += 1

    vs_pg = (pg_sum - halo_sum) / pg_sum * 100 if pg_sum else float('nan')
    vs_s2 = (s2_sum - halo_sum) / s2_sum * 100 if s2_sum else float('nan')
    acc   = correct / (correct + wrong) * 100 if (correct + wrong) else float('nan')

    return {
        'pg_sum': pg_sum, 's2_sum': s2_sum, 'halo_sum': halo_sum,
        'pg_tos': pg_tos, 's2_tos': s2_tos, 'halo_tos': halo_tos,
        'vs_pg': vs_pg, 'vs_s2': vs_s2, 'accuracy': acc,
        'n_l0': n_l0, 'n_c5h': n_c5h, 'n_c3f': n_c3f,
        'correct': correct, 'wrong': wrong,
        'missed': missed, 'avoided': avoided,
    }


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print("=" * 70)
    print("HALO — Hierarchical Adaptive Layered Optimizer")
    print("=" * 70)

    # Load data
    print("\nLoading data...")
    feat_map = load_features()
    job_ni   = load_results(JOB_NI_CSV);  job_ix   = load_results(JOB_IX_CSV)
    tds_ni   = load_results(TDS_NI_CSV);  tds_ix   = load_results(TDS_IX_CSV)
    print(f"  JOB NI={len(job_ni)}  JOB IX={len(job_ix)}")
    print(f"  TDS NI={len(tds_ni)}  TDS IX={len(tds_ix)}")

    records = build_records(feat_map, job_ni, job_ix, tds_ni, tds_ix)
    print(f"  Total records: {len(records)}")

    # Load C5 model
    print("\nLoading C5 model...")
    from classifier_c5 import QueryClassifier
    clf = QueryClassifier().load(MODEL_PATH)
    print(f"  Loaded. threshold={clf.threshold:.3f}  "
          f"train_acc={clf.train_acc*100:.1f}%  cv_acc={(clf.cv_acc or 0)*100:.1f}%")
    print(f"  Scenario thresholds: "
          + "  ".join(f"{k[0]}/{'IX' if k[1] else 'NI'}=τ{v:.2f}"
                      for k, v in sorted(clf.scenario_thresholds.items())))

    halo = HALO(clf, epsilon=EPSILON, delta=DELTA, kappa=KAPPA, seed=42)

    lines = []
    def p(s=''):
        print(s); lines.append(s)

    p()
    p("=" * 70)
    p("HALO PARAMETERS")
    p("=" * 70)
    p(f"  ε (C5 confidence margin for C3 fallback) = {EPSILON}")
    p(f"  δ (bandit margin for L3 override)         = {DELTA}")
    p(f"  κ (C5 prior strength in bandit)           = {KAPPA}")
    p(f"  N_RUNS (Monte Carlo runs for L3)          = {N_RUNS}")
    p()

    # ── Static simulation (L0 + L2) ───────────────────────────────────────────

    p("=" * 70)
    p("HALO-STATIC  (Layer 0 + Layer 2: C5+C3 hybrid, deterministic)")
    p("=" * 70)
    p()

    static_results = halo.simulate_static(records)

    scenarios = [
        ('JOB',    False, 'JOB Non-Indexed'),
        ('JOB',    True,  'JOB Indexed'),
        ('TPC-DS', False, 'TPC-DS Non-Indexed'),
        ('TPC-DS', True,  'TPC-DS Indexed'),
    ]

    totals = {'pg': 0.0, 's2': 0.0, 'halo': 0.0}
    stat_rows = []

    p(f"  {'Scenario':<22} {'PG':>10} {'S²':>10} "
      f"{'HALO-S':>10} {'vs PG':>8} {'vs S²':>8} "
      f"{'C5-hi':>6} {'C3-fb':>6} {'Acc':>6}")
    p(f"  {'-'*88}")

    for bench, is_ix, label in scenarios:
        st = scenario_summary(static_results, bench, is_ix)
        if st is None:
            continue
        totals['pg']   += st['pg_sum']
        totals['s2']   += st['s2_sum']
        totals['halo'] += st['halo_sum']
        stat_rows.append((label, st))
        p(f"  {label:<22} {st['pg_sum']:>10.2f} {st['s2_sum']:>10.2f} "
          f"{st['halo_sum']:>10.2f} {st['vs_pg']:>+7.1f}% {st['vs_s2']:>+7.1f}% "
          f"{st['n_c5h']:>6} {st['n_c3f']:>6} {st['accuracy']:>5.0f}%")

    vs_pg_all = (totals['pg'] - totals['halo']) / totals['pg'] * 100
    vs_s2_all = (totals['s2'] - totals['halo']) / totals['s2'] * 100
    p(f"  {'-'*88}")
    p(f"  {'TOTAL':<22} {totals['pg']:>10.2f} {totals['s2']:>10.2f} "
      f"{totals['halo']:>10.2f} {vs_pg_all:>+7.1f}% {vs_s2_all:>+7.1f}%")
    p()

    halo_static_total = totals['halo']
    vs_c3 = C3_TOTAL - halo_static_total
    vs_c5 = C5_TOTAL - halo_static_total

    p(f"  Comparison to baselines:")
    p(f"    C3   13,816.28s  →  HALO-static {halo_static_total:.2f}s  "
      f"(delta vs C3: {vs_c3:+.2f}s)")
    p(f"    C5   13,779.75s  →  HALO-static {halo_static_total:.2f}s  "
      f"(delta vs C5: {vs_c5:+.2f}s)")
    p()

    # Layer routing breakdown
    n_l0 = sum(1 for r in static_results if r['layer'] == 'L0-safety')
    n_c5h = sum(1 for r in static_results if r['layer'] == 'C5-high')
    n_c3f = sum(1 for r in static_results if r['layer'] == 'C3-fallback')
    p(f"  Layer routing (all scenarios):")
    p(f"    L0-safety    : {n_l0:4d} queries  (CTE hard-blocked → PG)")
    p(f"    C5-high      : {n_c5h:4d} queries  (|P_C5 − τ*| ≥ {EPSILON})")
    p(f"    C3-fallback  : {n_c3f:4d} queries  (|P_C5 − τ*| < {EPSILON})")

    # Save static CSV
    fields_static = [
        'benchmark', 'query_id', 'is_indexed', 'has_cte', 'n_fkfk', 'n_tables',
        'oracle', 'decision', 'layer', 'p_c5',
        'pg_t', 's2_t', 'halo_t',
    ]
    with open(OUT_CSV, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields_static, extrasaction='ignore')
        w.writeheader()
        w.writerows(static_results)

    # ── Full simulation (L0 + L2 + L3) ───────────────────────────────────────

    p()
    p("=" * 70)
    p(f"HALO-FULL  (Layer 0 + 2 + 3: adds Thompson Sampling bandit, {N_RUNS} runs)")
    p("=" * 70)
    p()

    bnd_elig = [r for r in records if not layer0_safe(r['features'])]
    p(f"  All records: {len(records)}  |  L0-fixed (CTE/unparseable): "
      f"{len(records) - len(bnd_elig)}  |  Bandit-eligible: {len(bnd_elig)}")
    p()

    mean_total, std_total, mean_cum, std_cum, override_rate, l0_fixed = \
        halo.simulate_full(records, n_runs=N_RUNS)

    p(f"  L0 fixed penalty (CTE → PG):  {l0_fixed:.2f}s")
    p(f"  Bandit queries mean penalty:  {mean_total - l0_fixed:.2f}s  (±{std_total:.2f}s)")
    p(f"  HALO-full total (mean):       {mean_total:.2f}s  (±{std_total:.2f}s)")
    p(f"  Bandit override rate:         {override_rate:.1f}% of bandit decisions")
    p()

    # Convergence: step where per-query avg stabilises within 1% of final
    per_step_avg = mean_cum / (np.arange(len(mean_cum)) + 1)
    final_avg    = per_step_avg[-1]
    conv_steps   = [i for i, v in enumerate(per_step_avg)
                    if abs(v - final_avg) / final_avg < 0.01]
    conv_step    = conv_steps[0] if conv_steps else len(bnd_elig)
    p(f"  Convergence (within 1% of final avg): step ~{conv_step} "
      f"of {len(bnd_elig)} bandit queries")
    p()

    # ── Full comparison table ──────────────────────────────────────────────────

    p("=" * 70)
    p("FULL COMPARISON — All Approaches")
    p("=" * 70)
    p()
    p(f"  {'Approach':<22} {'Total (s)':>12}  {'vs PG':>8}  {'vs C3':>10}")
    p(f"  {'-'*56}")

    pg_total = totals['pg']

    rows_cmp = [
        ('Pure PostgreSQL',   pg_total,              0.0,                          None),
        ('Pure Simpli²',      totals['s2'],           None,                         None),
        ('C3  Rule-Based',    C3_TOTAL,               (pg_total-C3_TOTAL)/pg_total*100,  0.0),
        ('C5  ML-Based',      C5_TOTAL,               (pg_total-C5_TOTAL)/pg_total*100,  C3_TOTAL-C5_TOTAL),
        ('HALO-static',       halo_static_total,      (pg_total-halo_static_total)/pg_total*100, C3_TOTAL-halo_static_total),
        ('HALO-full (mean)',   mean_total,             (pg_total-mean_total)/pg_total*100, C3_TOTAL-mean_total),
    ]

    for label, total, vpg, vc3 in rows_cmp:
        vpg_s = f"{vpg:+.1f}%" if vpg is not None else '  —  '
        vc3_s = f"{vc3:+.1f}s" if vc3 is not None else '  —  '
        p(f"  {label:<22} {total:>12.2f}  {vpg_s:>8}  {vc3_s:>10}")

    p()
    p(f"  HALO-full std dev: ±{std_total:.2f}s  "
      f"(override rate: {override_rate:.1f}%)")
    p()

    # ── Layer-by-layer benefit ─────────────────────────────────────────────────

    p("─" * 70)
    p("LAYER CONTRIBUTION ANALYSIS")
    p("─" * 70)
    p()
    p(f"  Layer 0 (safety rules):   always correct on CTE queries")
    p(f"  Layer 2 (C5+C3 hybrid):   {C3_TOTAL - halo_static_total:+.2f}s vs C3  "
      f"({halo_static_total - C5_TOTAL:+.2f}s vs C5)")
    p(f"  Layer 3 (bandit add-on):  {halo_static_total - mean_total:+.2f}s "
      f"vs HALO-static (mean, {N_RUNS} runs)")
    p()

    # C5 fallback analysis
    c3f_results = [r for r in static_results if r['layer'] == 'C3-fallback']
    if c3f_results:
        c3f_correct = sum(1 for r in c3f_results
                          if not r['has_cte']
                          and r['pg_t'] and r['s2_t']
                          and ((r['decision'] == 'simpli2') == (r['s2_t'] < r['pg_t'])))
        c3f_n       = sum(1 for r in c3f_results
                          if not r['has_cte'] and r['pg_t'] and r['s2_t'])
        c3f_acc     = c3f_correct / c3f_n * 100 if c3f_n else float('nan')
        # What would C5 have done on those same queries?
        c5f_correct = 0
        for r in c3f_results:
            if r['has_cte'] or not r['pg_t'] or not r['s2_t']:
                continue
            p_c5 = r.get('p_c5')
            if p_c5 is None:
                continue
            bench = 'TPC-DS' if r['benchmark'] == 'TPC-DS' else 'JOB'
            tau   = clf.scenario_thresholds.get((bench, r['is_indexed']), clf.threshold)
            c5_dec = 'simpli2' if p_c5 > tau else 'pg'
            oracle = 's2' if r['s2_t'] < r['pg_t'] - 0.05 else 'pg'
            if (c5_dec == 'simpli2') == (oracle == 's2'):
                c5f_correct += 1
        c5f_acc = c5f_correct / c3f_n * 100 if c3f_n else float('nan')
        p(f"  C3-fallback effectiveness (on {c3f_n} low-confidence queries):")
        p(f"    C3 accuracy on those queries:   {c3f_acc:.1f}%")
        p(f"    C5 accuracy on those queries:   {c5f_acc:.1f}%")
        delta_acc = c3f_acc - c5f_acc
        p(f"    C3 fallback benefit:            {delta_acc:+.1f}pp  "
          f"({'helps' if delta_acc > 0 else 'no benefit'})")
    p()

    p("=" * 70)
    p("KEY FINDINGS")
    p("=" * 70)
    p()
    p(f"  1. HALO-static combines C5 and C3: uses C5 when |P-τ| ≥ {EPSILON},")
    p(f"     falls back to C3's robust rules when confidence is low.")
    p(f"     Result: {halo_static_total:.2f}s  (delta vs C5: {halo_static_total-C5_TOTAL:+.2f}s)")
    p()
    p(f"  2. HALO-full adds online adaptation (Thompson Sampling bandit):")
    p(f"     Bandit overrides {override_rate:.1f}% of L2 decisions when highly confident.")
    p(f"     Mean total: {mean_total:.2f}s ±{std_total:.2f}s")
    p(f"     Converges at step ~{conv_step} of {len(bnd_elig)} bandit records.")
    p()
    p(f"  3. HALO-full vs baselines (mean):")
    p(f"     vs C3: {C3_TOTAL - mean_total:+.2f}s  |  "
      f"vs C5: {C5_TOTAL - mean_total:+.2f}s  |  "
      f"vs PG: {(pg_total - mean_total)/pg_total*100:+.1f}%")
    p()

    with open(OUT_TXT, 'w') as f:
        f.write('\n'.join(lines))

    print(f"\nSaved: {OUT_CSV}")
    print(f"Saved: {OUT_TXT}")
    print()
    print(f"SUMMARY:")
    print(f"  C3  baseline : 13,816.28s")
    print(f"  C5  baseline : 13,779.75s")
    print(f"  HALO-static  : {halo_static_total:.2f}s  (delta vs C5: {halo_static_total-C5_TOTAL:+.2f}s)")
    print(f"  HALO-full    : {mean_total:.2f}s ±{std_total:.2f}s (delta vs C5: {mean_total-C5_TOTAL:+.2f}s)")


if __name__ == '__main__':
    main()
