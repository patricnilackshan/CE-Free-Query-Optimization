"""
Option 3 — Combined C4 + C5 System
=====================================
C5 already decided routing (PG vs Simpli²) — we read those decisions
directly from c5_simulation.csv to avoid re-running the classifier.

For TPC-DS non-indexed queries where C5 chose Simpli²,
substitute the C4-rewritten query time (from c4_benchmark.csv)
when available. Everything else stays the same as C5.

Usage:
  conda run -n db-internals python experiments/combined_c4c5.py

Output: results/combined_c4c5.txt
"""

import os, csv

BASE        = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS_DIR = os.path.join(BASE, "results")

C5_SIM_CSV = os.path.join(RESULTS_DIR, "c5_simulation.csv")
C4_CSV     = os.path.join(RESULTS_DIR, "c4_benchmark.csv")
OUT_TXT    = os.path.join(RESULTS_DIR, "combined_c4c5.txt")

TIMEOUT_S = 300.0


def load_c4_times():
    """C4 times keyed by TPC-DS query number (int)."""
    times = {}
    with open(C4_CSV) as f:
        for r in csv.DictReader(f):
            c4 = r.get('c4_s', '')
            if c4:
                times[int(r['query'])] = float(c4)
    return times


def main():
    c4_times = load_c4_times()
    print(f"C4 times available for {len(c4_times)} TPC-DS queries (non-indexed)")

    totals = {
        'JOB_NI': 0.0, 'JOB_IX': 0.0,
        'TPCDS_NI': 0.0, 'TPCDS_IX': 0.0,
    }
    c5_totals = {k: 0.0 for k in totals}

    c4_used, c4_saving = 0, 0.0

    with open(C5_SIM_CSV) as f:
        for r in csv.DictReader(f):
            bench  = r['benchmark']
            qid    = r['query_id']
            prefix = 'TPCDS' if bench == 'TPC-DS' else 'JOB'

            # ── Non-indexed ──────────────────────────────────────────────────
            dec_ni  = r['decision_ni']
            pg_ni   = float(r['pg_ni'])   if r['pg_ni']  else None
            s2_ni   = float(r['s2_ni'])   if r['s2_ni']  else None
            hyb_ni  = float(r['hybrid_ni']) if r['hybrid_ni'] else None

            # hybrid_ni is empty when the chosen path timed out → penalty = TIMEOUT_S
            c5_ni = hyb_ni if hyb_ni is not None else TIMEOUT_S
            c5_totals[prefix + '_NI'] += c5_ni

            combined_ni = c5_ni  # default: same as C5
            if dec_ni == 'simpli2' and bench == 'TPC-DS':
                try:
                    qnum = int(qid)
                    if qnum in c4_times:
                        s2_used     = s2_ni if s2_ni is not None else TIMEOUT_S
                        combined_ni = c4_times[qnum]
                        c4_used    += 1
                        c4_saving  += s2_used - c4_times[qnum]
                except (ValueError, TypeError):
                    pass
            totals[prefix + '_NI'] += combined_ni

            # ── Indexed ──────────────────────────────────────────────────────
            dec_ix  = r['decision_ix']
            hyb_ix  = float(r['hybrid_ix']) if r['hybrid_ix'] else None

            c5_ix = hyb_ix if hyb_ix is not None else TIMEOUT_S
            c5_totals[prefix + '_IX'] += c5_ix
            totals[prefix + '_IX']    += c5_ix  # no C4 for indexed

    combined_total = sum(totals.values())
    c5_total_check = sum(c5_totals.values())

    C3_TOTAL = 13816.28
    C5_TOTAL = 13779.75
    PG_TOTAL = 14181.72
    S2_TOTAL = 24512.65

    C5_SCENARIO = {
        'JOB_NI': 208.31, 'JOB_IX': 122.30,
        'TPCDS_NI': 6737.38, 'TPCDS_IX': 6711.76,
    }

    lines = []
    def p(s=''):
        print(s); lines.append(s)

    p("=" * 65)
    p("OPTION 3 — COMBINED C4 + C5 SYSTEM")
    p("=" * 65)
    p()
    p("  C5 routing decisions are kept exactly as-is.")
    p("  Only change: when C5 picks Simpli² on TPC-DS non-indexed,")
    p("  swap in the C4-rewritten query time where available.")
    p()
    p(f"  C4 substitutions applied: {c4_used} queries")
    p(f"  Time saved by C4 swaps:   {c4_saving:.2f}s")
    p()
    p("─" * 65)
    p(f"  {'Scenario':<22} {'C5 only':>10}  {'C4+C5':>10}  {'Δ (saved)':>12}")
    p(f"  {'-'*57}")

    labels = [
        ('JOB_NI',   'JOB Non-indexed'),
        ('JOB_IX',   'JOB Indexed'),
        ('TPCDS_NI', 'TPC-DS Non-indexed'),
        ('TPCDS_IX', 'TPC-DS Indexed'),
    ]
    for sk, label in labels:
        c5_s    = C5_SCENARIO[sk]
        c4c5_s  = totals[sk]
        delta   = c5_s - c4c5_s
        p(f"  {label:<22} {c5_s:>10.2f}s  {c4c5_s:>10.2f}s  {delta:>+11.2f}s")

    p(f"  {'-'*57}")
    delta_total = C5_TOTAL - combined_total
    p(f"  {'TOTAL':<22} {C5_TOTAL:>10.2f}s  {combined_total:>10.2f}s  {delta_total:>+11.2f}s")
    p()
    p("=" * 65)
    p("FULL COMPARISON — All Systems")
    p("=" * 65)
    p(f"  {'System':<28} {'Total':>12}  {'vs PG':>9}  {'vs S²':>9}")
    p(f"  {'-'*60}")
    p(f"  {'Pure Simpli²':<28} {S2_TOTAL:>12.2f}s"
      f"  {(PG_TOTAL-S2_TOTAL)/PG_TOTAL*100:>+8.1f}%  {'—':>9}")
    p(f"  {'Pure PostgreSQL':<28} {PG_TOTAL:>12.2f}s"
      f"  {'—':>9}  {(S2_TOTAL-PG_TOTAL)/S2_TOTAL*100:>+8.1f}%")
    p(f"  {'C3 Rule-Based':<28} {C3_TOTAL:>12.2f}s"
      f"  {(PG_TOTAL-C3_TOTAL)/PG_TOTAL*100:>+8.1f}%  {(S2_TOTAL-C3_TOTAL)/S2_TOTAL*100:>+8.1f}%")
    p(f"  {'C5 ML-Based':<28} {C5_TOTAL:>12.2f}s"
      f"  {(PG_TOTAL-C5_TOTAL)/PG_TOTAL*100:>+8.1f}%  {(S2_TOTAL-C5_TOTAL)/S2_TOTAL*100:>+8.1f}%")
    p(f"  {'C4 + C5 Combined':<28} {combined_total:>12.2f}s"
      f"  {(PG_TOTAL-combined_total)/PG_TOTAL*100:>+8.1f}%  {(S2_TOTAL-combined_total)/S2_TOTAL*100:>+8.1f}%")
    p()
    p("  Interpretation:")
    gain = C5_TOTAL - combined_total
    p(f"  C4+C5 saves an additional {gain:.2f}s over C5 alone.")
    p(f"  The gain comes from {c4_used} TPC-DS non-indexed queries where C5")
    p(f"  routes to Simpli² and C4's selectivity ordering is faster.")
    p("=" * 65)

    with open(OUT_TXT, 'w') as f:
        f.write('\n'.join(lines))
    print(f"\nSaved: {OUT_TXT}")


if __name__ == '__main__':
    main()
