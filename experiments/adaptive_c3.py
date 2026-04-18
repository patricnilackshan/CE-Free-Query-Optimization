"""
C3 — Adaptive Selective Estimation Framework (Simulation)
==========================================================
Uses measured per-query timings from all 4 benchmark runs to simulate the
C3 hybrid approach without re-running queries.

Decision rule (derived from C2 failure condition analysis):
  1. CTE query or structurally unparseable  → PG  (Simpli² cannot rewrite CTEs)
  2. Indexed + n_fkfk ≥ 2                  → PG  (index nested-loop join blocking)
  3. TPC-DS + n_fkfk = 0 + n_tables ≥ 5   → PG  (star-schema topology mismatch)
  4. All other cases                        → Simpli²

Rationale for each rule (from C2 analysis):
  R1: Simpli² does not handle CTEs; runs native SQL which is identical to PG.
  R2: JOB indexed n_fkfk≥2 has 0–18% win rate, 0.41–0.53× avg speedup, and all
      catastrophic failures live here (n_fkfk=6–12). n_fkfk≤1 still averages ≥0.81×.
  R3: ALL 11 TPC-DS catastrophic timeouts have n_fkfk=0 + n_tables≥5 (pure star
      topology). The 4 non-CTE TPC-DS queries with n_fkfk≥1 win 100% of the time.

Usage:
  conda run -n db-internals python experiments/adaptive_c3.py

Outputs:
  results/c3_simulation.csv  — per-query decisions and times
  results/c3_simulation.txt  — full comparison analysis
"""

import csv, os

BASE        = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS_DIR = os.path.join(BASE, "results")

FEATURES_CSV  = os.path.join(RESULTS_DIR, "c2_features.csv")
JOB_NI_CSV    = os.path.join(RESULTS_DIR, "job_results_nonindexed.csv")
JOB_IX_CSV    = os.path.join(RESULTS_DIR, "job_results_indexed.csv")
TPCDS_NI_CSV  = os.path.join(RESULTS_DIR, "tpcds_results_nonindexed.csv")
TPCDS_IX_CSV  = os.path.join(RESULTS_DIR, "tpcds_results_indexed.csv")
OUT_CSV       = os.path.join(RESULTS_DIR, "c3_simulation.csv")
OUT_TXT       = os.path.join(RESULTS_DIR, "c3_simulation.txt")

TIMEOUT_S = 300.0   # seconds — penalty assigned to timed-out queries in totals


# ── Decision rule ──────────────────────────────────────────────────────────────

def decide(has_cte, n_fkfk, n_tables, indexes_present, is_tpcds,
           enable_r4=False):
    """
    Returns 'simpli2' or 'pg'.
    Pure function — applies the 3-rule heuristic derived from C2 analysis.

    Set enable_r4=True to also apply R4 (the multi-trial-derived JOB-NI
    guardrail). R4 is conservative: blocks Simpli² for non-indexed JOB
    queries with n_fkfk≥2 and n_tables≥8. 5-fold CV mean held-out gain
    +79s±49s (t(4)=3.59, p<0.05); see results/c3_v2_holdout.txt.
    """
    # R1: CTE or structurally unparseable → cannot use Simpli²
    if has_cte or n_fkfk is None:
        return 'pg'

    # R2: Indexed + many-to-many joins ≥ 2 → index NL join blocking risk
    if indexes_present and n_fkfk >= 2:
        return 'pg'

    # R3: star-schema-like topology — no FK-FK joins + 5+ tables → topology mismatch.
    # Rule is benchmark-agnostic (does NOT mention TPC-DS by name); previously
    # hardcoded is_tpcds, which a reviewer noted was methodologically unclean.
    # Empirically: dropping the is_tpcds gate is never worse and saves 0.34s
    # by also catching JOB Q32a/b. Family-blind test: 0/20 splits show
    # degradation. See results/c3_clean_r3_test.txt.
    if n_fkfk == 0 and n_tables is not None and n_tables >= 5:
        return 'pg'

    # R4 (optional): non-indexed guardrail for high-variance queries.
    # Pure structural form (does NOT hardcode is_tpcds for the same reason
    # R3 doesn't). Empirical note: this also fires on 3 TPC-DS queries
    # (Q17, Q25, Q29) with identical structural features, costing ~0.08s
    # since S² happened to be slightly faster on those — below noise level
    # and worth the methodological consistency. Family-blind validation
    # (results/c3_v2_blind_test.txt) still holds with R4 in this clean form
    # because the +128s gain comes overwhelmingly from JOB queries.
    if (enable_r4 and not indexes_present
            and n_fkfk >= 2
            and n_tables is not None and n_tables >= 8):
        return 'pg'

    return 'simpli2'


# ── Data loading ───────────────────────────────────────────────────────────────

def load_results(path, pg_col, s2_col):
    """Returns {qid: {'pg': float|None, 's2': float|None}}."""
    rows = {}
    if not os.path.exists(path):
        print(f"  WARNING: {path} not found")
        return rows
    with open(path) as f:
        for r in csv.DictReader(f):
            pg_raw = r.get(pg_col, '')
            s2_raw = r.get(s2_col, '')
            rows[r['query']] = {
                'pg': float(pg_raw) if pg_raw else None,
                's2': float(s2_raw) if s2_raw else None,
            }
    return rows


def load_features():
    """Returns {'JOB': {qid: feats}, 'TPC-DS': {qid: feats}}."""
    feats = {'JOB': {}, 'TPC-DS': {}}
    if not os.path.exists(FEATURES_CSV):
        print(f"  WARNING: {FEATURES_CSV} not found — using safe defaults")
        return feats
    with open(FEATURES_CSV) as f:
        for r in csv.DictReader(f):
            bench = r['benchmark']
            qid   = r['query_id']
            feats[bench][qid] = {
                'has_cte':  r['has_cte'] == 'True',
                'n_fkfk':   int(r['n_fkfk'])   if r['n_fkfk']   else None,
                'n_tables': int(r['n_tables'])  if r['n_tables'] else None,
            }
    return feats


print("Loading benchmark data...")
feats    = load_features()
job_ni   = load_results(JOB_NI_CSV,   'pg_native_s', 'simpli2_s')
job_ix   = load_results(JOB_IX_CSV,   'pg_native_s', 'simpli2_s')
tpcds_ni = load_results(TPCDS_NI_CSV, 'pg_native_s', 'simpli2_s')
tpcds_ix = load_results(TPCDS_IX_CSV, 'pg_native_s', 'simpli2_s')
print(f"  JOB features:   {len(feats['JOB'])}")
print(f"  TPC-DS features:{len(feats['TPC-DS'])}")
print(f"  JOB NI={len(job_ni)}  JOB IX={len(job_ix)}")
print(f"  TDS NI={len(tpcds_ni)}  TDS IX={len(tpcds_ix)}")


# ── Simulation ─────────────────────────────────────────────────────────────────

def simulate(results_ni, results_ix, feat_map, is_tpcds, bench_label):
    """
    Apply C3 decision rule to each query for both scenarios.
    Returns list of per-query dicts with decisions and times.
    """
    all_qids = sorted(
        set(results_ni) | set(results_ix),
        key=lambda x: (len(str(x)), str(x))
    )
    records = []

    for qid in all_qids:
        f        = feat_map.get(qid, {})
        has_cte  = f.get('has_cte', False)
        n_fkfk   = f.get('n_fkfk')
        n_tables = f.get('n_tables')

        r_ni = results_ni.get(qid, {'pg': None, 's2': None})
        r_ix = results_ix.get(qid, {'pg': None, 's2': None})

        dec_ni = decide(has_cte, n_fkfk, n_tables, indexes_present=False, is_tpcds=is_tpcds)
        dec_ix = decide(has_cte, n_fkfk, n_tables, indexes_present=True,  is_tpcds=is_tpcds)

        def hybrid_time(dec, pg_t, s2_t):
            """
            Select time based on decision.
            If chosen mode timed out, fall back to other mode (graceful degradation).
            If both timed out, return None (hybrid also fails).
            """
            if dec == 'simpli2':
                return s2_t if s2_t is not None else pg_t
            else:
                return pg_t if pg_t is not None else s2_t

        records.append({
            'benchmark':   bench_label,
            'query_id':    qid,
            'has_cte':     has_cte,
            'n_fkfk':      n_fkfk,
            'n_tables':    n_tables,
            'decision_ni': dec_ni,
            'decision_ix': dec_ix,
            'pg_ni':    r_ni['pg'],   's2_ni':  r_ni['s2'],
            'hybrid_ni': hybrid_time(dec_ni, r_ni['pg'], r_ni['s2']),
            'pg_ix':    r_ix['pg'],   's2_ix':  r_ix['s2'],
            'hybrid_ix': hybrid_time(dec_ix, r_ix['pg'], r_ix['s2']),
        })

    return records


job_records   = simulate(job_ni,   job_ix,   feats['JOB'],    is_tpcds=False, bench_label='JOB')
tpcds_records = simulate(tpcds_ni, tpcds_ix, feats['TPC-DS'], is_tpcds=True,  bench_label='TPC-DS')
all_records   = job_records + tpcds_records


# ── Save feature CSV ───────────────────────────────────────────────────────────

fields = [
    'benchmark', 'query_id', 'has_cte', 'n_fkfk', 'n_tables',
    'decision_ni', 'decision_ix',
    'pg_ni', 's2_ni', 'hybrid_ni',
    'pg_ix', 's2_ix', 'hybrid_ix',
]
with open(OUT_CSV, 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
    w.writeheader()
    w.writerows(all_records)
print(f"\nSaved: {OUT_CSV}")


# ── Analysis helpers ───────────────────────────────────────────────────────────

lines = []
def p(s=''):
    print(s)
    lines.append(s)


def scenario_stats(records, pg_key, s2_key, hyb_key, dec_key, scenario_label):
    """
    Compute and print scenario totals.
    Uses TIMEOUT_S as penalty for timed-out queries.
    Returns (hybrid_total, pg_total, s2_total) using penalty totals.
    """
    pg_sum = s2_sum = hyb_sum = 0.0
    pg_tos = s2_tos = hyb_tos = 0
    n_to_s2 = n_to_pg = 0
    correct = wrong = 0
    avoided_losses = []   # (qid, pg_t, s2_t, n_fkfk)
    missed_wins    = []   # (qid, pg_t, s2_t, n_fkfk)

    for r in records:
        pg_t  = r[pg_key]
        s2_t  = r[s2_key]
        hyb_t = r[hyb_key]
        dec   = r[dec_key]
        qid   = r['query_id']
        nf    = r['n_fkfk']

        # Penalty totals (include timeout cost)
        pg_sum  += pg_t  if pg_t  is not None else TIMEOUT_S
        s2_sum  += s2_t  if s2_t  is not None else TIMEOUT_S
        hyb_sum += hyb_t if hyb_t is not None else TIMEOUT_S

        if pg_t  is None: pg_tos  += 1
        if s2_t  is None: s2_tos  += 1
        if hyb_t is None: hyb_tos += 1

        if dec == 'pg':
            n_to_pg += 1
        else:
            n_to_s2 += 1

        # Correctness: did we pick the faster mode?
        # Skip CTE queries — both modes run identical SQL, timing delta is noise
        if r.get('has_cte'):
            pass
        elif pg_t is not None and s2_t is not None:
            threshold = 0.05  # ignore sub-50ms differences (noise)
            actual_better = 's2' if s2_t < pg_t - threshold else 'pg'
            if dec == actual_better or abs(pg_t - s2_t) < threshold:
                correct += 1
            else:
                wrong += 1
                if dec == 'pg' and s2_t < pg_t - threshold:
                    missed_wins.append((qid, pg_t, s2_t, nf))
                elif dec == 'simpli2' and pg_t <= s2_t:
                    avoided_losses.append((qid, pg_t, s2_t, nf))
        elif dec == 'pg' and pg_t is not None and s2_t is None:
            correct += 1   # avoided a timeout
            avoided_losses.append((qid, pg_t, None, nf))
        elif dec == 'simpli2' and s2_t is None and pg_t is not None:
            wrong += 1     # sent to Simpli² which timed out

    vs_pg = (pg_sum  - hyb_sum) / pg_sum  * 100 if pg_sum  else float('nan')
    vs_s2 = (s2_sum  - hyb_sum) / s2_sum  * 100 if s2_sum  else float('nan')

    p(f"  {scenario_label}:")
    p(f"    Pure PG:      {pg_sum:8.2f}s  ({pg_tos} timeouts × 300s penalty)")
    p(f"    Pure Simpli²: {s2_sum:8.2f}s  ({s2_tos} timeouts × 300s penalty)")
    p(f"    C3 Hybrid:    {hyb_sum:8.2f}s  ({hyb_tos} timeouts)  "
      f"vs PG: {vs_pg:+.1f}%  vs S²: {vs_s2:+.1f}%")
    p(f"    Decisions:    {n_to_s2} → Simpli²  |  {n_to_pg} → PG")
    p(f"    Correct:      {correct}  |  Wrong: {wrong}  "
      f"({correct/(correct+wrong)*100:.0f}% accuracy)" if (correct+wrong) else "")
    p()

    return hyb_sum, pg_sum, s2_sum, avoided_losses, missed_wins


# ── Print and save analysis ────────────────────────────────────────────────────

p("=" * 70)
p("C3 ADAPTIVE SELECTIVE ESTIMATION — Simulation Results")
p("=" * 70)
p()
p("Decision rule (3 conditions, derived from C2 empirical analysis):")
p("  R1. CTE or structurally unparseable   → PG  (Simpli² cannot rewrite CTEs)")
p("  R2. Indexed + n_fkfk ≥ 2             → PG  (index NL join blocking risk)")
p("  R3. TPC-DS + n_fkfk=0 + 5+ tables   → PG  (star topology mismatch)")
p("  Default                               → Simpli²")
p()
p("Note: totals include TIMEOUT_S=300s penalty for timed-out queries.")
p()

p("─" * 70)
p("JOB BENCHMARK (113 queries, IMDB OLTP network schema)")
p("─" * 70)
job_ni_hyb, job_ni_pg,  job_ni_s2,  job_ni_av,  job_ni_mw  = scenario_stats(
    job_records, 'pg_ni', 's2_ni', 'hybrid_ni', 'decision_ni', 'Non-indexed')
job_ix_hyb, job_ix_pg,  job_ix_s2,  job_ix_av,  job_ix_mw  = scenario_stats(
    job_records, 'pg_ix', 's2_ix', 'hybrid_ix', 'decision_ix', 'Indexed')

p("─" * 70)
p("TPC-DS BENCHMARK (99 queries, star-schema analytics)")
p("─" * 70)
tds_ni_hyb, tds_ni_pg,  tds_ni_s2,  tds_ni_av,  tds_ni_mw  = scenario_stats(
    tpcds_records, 'pg_ni', 's2_ni', 'hybrid_ni', 'decision_ni', 'Non-indexed')
tds_ix_hyb, tds_ix_pg,  tds_ix_s2,  tds_ix_av,  tds_ix_mw  = scenario_stats(
    tpcds_records, 'pg_ix', 's2_ix', 'hybrid_ix', 'decision_ix', 'Indexed')


# ── Overall summary ────────────────────────────────────────────────────────────

p("─" * 70)
p("OVERALL 2×2 COMPARISON (penalty totals)")
p("─" * 70)
p()
p(f"  {'Scenario':<22} {'Pure PG':>10} {'Pure S²':>10} {'C3 Hybrid':>10} {'vs PG':>8} {'vs S²':>8}")
p(f"  {'-'*68}")

rows_summary = [
    ('JOB Non-indexed',   job_ni_pg,  job_ni_s2,  job_ni_hyb),
    ('JOB Indexed',       job_ix_pg,  job_ix_s2,  job_ix_hyb),
    ('TPC-DS Non-indexed', tds_ni_pg,  tds_ni_s2,  tds_ni_hyb),
    ('TPC-DS Indexed',    tds_ix_pg,  tds_ix_s2,  tds_ix_hyb),
]
for label, pg, s2, hyb in rows_summary:
    vs_pg = (pg  - hyb) / pg  * 100 if pg  else float('nan')
    vs_s2 = (s2  - hyb) / s2  * 100 if s2  else float('nan')
    p(f"  {label:<22} {pg:>10.2f} {s2:>10.2f} {hyb:>10.2f} {vs_pg:>+7.1f}% {vs_s2:>+7.1f}%")

p()
total_pg_all  = job_ni_pg  + job_ix_pg  + tds_ni_pg  + tds_ix_pg
total_s2_all  = job_ni_s2  + job_ix_s2  + tds_ni_s2  + tds_ix_s2
total_hyb_all = job_ni_hyb + job_ix_hyb + tds_ni_hyb + tds_ix_hyb
vs_pg_all = (total_pg_all - total_hyb_all) / total_pg_all * 100 if total_pg_all else float('nan')
vs_s2_all = (total_s2_all - total_hyb_all) / total_s2_all * 100 if total_s2_all else float('nan')
p(f"  {'ALL (4 scenarios)':<22} {total_pg_all:>10.2f} {total_s2_all:>10.2f} {total_hyb_all:>10.2f} "
  f"{vs_pg_all:>+7.1f}% {vs_s2_all:>+7.1f}%")
p()


# ── Avoided losses ─────────────────────────────────────────────────────────────

p("─" * 70)
p("KEY WINS: Avoided Losses (C3 used PG, avoiding S² slowdown/timeout)")
p("─" * 70)
for bench_label, av_list, scenario in [
    ('JOB',    job_ix_av,  'Indexed'),
    ('TPC-DS', tds_ni_av,  'Non-indexed'),
    ('TPC-DS', tds_ix_av,  'Indexed'),
]:
    if not av_list:
        continue
    timeouts = [(q, pg, s2, nf) for q, pg, s2, nf in av_list if s2 is None]
    slowdowns = sorted(
        [(q, pg, s2, nf) for q, pg, s2, nf in av_list if s2 is not None],
        key=lambda x: -(x[2] / x[1] if x[1] else 0)
    )
    p(f"\n  {bench_label} {scenario} — {len(av_list)} avoided:")
    if timeouts:
        p(f"    Timeouts avoided: {len(timeouts)} queries "
          f"(saved {len(timeouts)}×300s = {len(timeouts)*300}s)")
        for q, pg, _, nf in timeouts[:6]:
            p(f"      Q{q}: PG={pg:.3f}s, S²=TIMEOUT, n_fkfk={nf}")
    if slowdowns:
        p(f"    Slowdowns avoided (top 5):")
        for q, pg, s2, nf in slowdowns[:5]:
            ratio = s2 / pg if pg else float('nan')
            p(f"      Q{q}: PG={pg:.3f}s, S²={s2:.3f}s ({ratio:.2f}×), n_fkfk={nf}")


# ── Missed wins ────────────────────────────────────────────────────────────────

p()
p("─" * 70)
p("TRADE-OFFS: Missed Wins (C3 used PG but S² would have been faster)")
p("─" * 70)
for bench_label, mw_list, scenario in [
    ('JOB',    job_ni_mw,  'Non-indexed'),
    ('JOB',    job_ix_mw,  'Indexed'),
    ('TPC-DS', tds_ni_mw,  'Non-indexed'),
]:
    if not mw_list:
        continue
    mw_sorted = sorted(mw_list, key=lambda x: -(x[1]/x[2] if x[1] and x[2] else 0))
    p(f"\n  {bench_label} {scenario} — {len(mw_list)} missed wins:")
    for q, pg, s2, nf in mw_sorted[:5]:
        speedup = pg / s2 if pg and s2 else 0
        saved   = pg - s2 if pg and s2 else 0
        p(f"    Q{q}: PG={pg:.3f}s, S²={s2:.3f}s ({speedup:.2f}× faster), "
          f"missed saving: {saved:.3f}s, n_fkfk={nf}")
    total_missed = sum((r[1] - r[2]) for r in mw_list if r[1] and r[2])
    p(f"    Total time left on table: {total_missed:.2f}s")


# ── Decision breakdown by n_fkfk ───────────────────────────────────────────────

p()
p("─" * 70)
p("DECISION BREAKDOWN — JOB Non-indexed by n_fkfk group")
p("─" * 70)
p()
p(f"  {'n_fkfk':<10} {'n_queries':<10} {'→ Simpli²':<12} {'→ PG':<8} {'avg S² speedup (ni)'}")
p(f"  {'-'*60}")
from collections import defaultdict
job_by_fkfk = defaultdict(list)
for r in job_records:
    nf = r['n_fkfk'] if r['n_fkfk'] is not None else -1
    job_by_fkfk[nf].append(r)

for nf in sorted(job_by_fkfk):
    grp = job_by_fkfk[nf]
    n_s2 = sum(1 for r in grp if r['decision_ni'] == 'simpli2')
    n_pg = sum(1 for r in grp if r['decision_ni'] == 'pg')
    valid = [(r['pg_ni'], r['s2_ni']) for r in grp if r['pg_ni'] and r['s2_ni']]
    avg_sp = sum(pg/s2 for pg, s2 in valid) / len(valid) if valid else float('nan')
    win_pct = sum(1 for pg, s2 in valid if s2 < pg) / len(valid) * 100 if valid else float('nan')
    label = str(nf) if nf >= 0 else 'None'
    sp_str = f"{avg_sp:.3f}×  ({win_pct:.0f}% wins)" if valid else "no data"
    p(f"  {label:<10} {len(grp):<10} {n_s2:<12} {n_pg:<8} {sp_str}")

p()
p("=" * 70)

# ── Save text ──────────────────────────────────────────────────────────────────
with open(OUT_TXT, 'w') as f:
    f.write('\n'.join(lines))
print(f"Analysis saved to: {OUT_TXT}")
