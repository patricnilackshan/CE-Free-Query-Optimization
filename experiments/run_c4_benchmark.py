"""
C4 Benchmark — Selectivity-Aware Cost Model Evaluation
=======================================================
Compares three modes on the 54 TPC-DS queries where C4 rewrote the join order:

  1. PG Native   (join_collapse_limit=8)  — already measured, loaded from CSV
  2. S² Baseline (output-queries/)        — original Simpli² order
  3. C4 Enhanced (output-queries-c4/)     — selectivity-weighted order

Runs non-indexed only (the scenario where join ordering matters most and
where we have no timeout pressure from indexed NL blocking).

Usage:
  conda run -n db-internals python experiments/run_c4_benchmark.py

Outputs:
  results/c4_benchmark.csv  — per-query timing for all 3 modes
  results/c4_benchmark.txt  — summary comparison
"""

import psycopg2, os, time, csv, sys, re

BASE        = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS_DIR = os.path.join(BASE, "results")
S2_DIR      = os.path.join(BASE, "tpcds/output-queries")
C4_DIR      = os.path.join(BASE, "tpcds/output-queries-c4")
NATIVE_DIR  = os.path.join(BASE, "tpcds/queries")

OUT_CSV = os.path.join(RESULTS_DIR, "c4_benchmark.csv")
OUT_TXT = os.path.join(RESULTS_DIR, "c4_benchmark.txt")

EXISTING_NI = os.path.join(RESULTS_DIR, "tpcds_results_nonindexed.csv")

TIMEOUT_MS  = 300_000   # 300s per query
TIMEOUT_S   = 300.0

DB = {"dbname": "tpcds", "user": os.environ.get("PGUSER", "postgres"), "password": os.environ.get("PGPASSWORD", "postgres"),
      "host": os.environ.get("PGHOST", "localhost"), "port": int(os.environ.get("PGPORT", "5432"))}


# ── Identify C4-rewritten queries ─────────────────────────────────────────────

def get_rewritten_queries():
    """Return set of query numbers that C4 actually rewrote (status=rewritten)."""
    rewritten = set()
    for i in range(1, 100):
        path = os.path.join(C4_DIR, f"query{i}.sql")
        if not os.path.exists(path):
            continue
        first_line = open(path).readline()
        if 'status: rewritten' in first_line:
            rewritten.add(i)
    return rewritten


def load_existing_pg_times():
    """Load PG native times from already-run non-indexed benchmark."""
    times = {}
    if not os.path.exists(EXISTING_NI):
        return times
    with open(EXISTING_NI) as f:
        for r in csv.DictReader(f):
            pg = r.get('pg_native_s', '')
            if pg:
                times[int(r['query'])] = float(pg)
    return times


# ── Query runner ──────────────────────────────────────────────────────────────

def run_query(conn, sql, label):
    try:
        cur = conn.cursor()
        cur.execute(f"SET statement_timeout = {TIMEOUT_MS};")
        t0 = time.time()
        cur.execute(sql)
        cur.fetchall()
        elapsed = round(time.time() - t0, 4)
        cur.execute("RESET statement_timeout;")
        return elapsed
    except Exception as e:
        conn.rollback()
        return None


def run_all(conn, query_nums, query_dir, settings, mode_label):
    """Run all queries in query_dir with given PG settings."""
    results = {}
    cur = conn.cursor()
    for s in settings:
        cur.execute(s)
    conn.commit()

    total = 0.0
    for qnum in sorted(query_nums):
        path = os.path.join(query_dir, f"query{qnum}.sql")
        if not os.path.exists(path):
            print(f"  [{mode_label}] Q{qnum}: MISSING")
            results[qnum] = None
            continue
        sql = open(path).read()
        sql = re.sub(r'^--.*\n', '', sql, count=1)   # strip header comment

        t = run_query(conn, sql, mode_label)
        if t is None:
            print(f"  [{mode_label}] Q{qnum:>2}: TIMEOUT/FAIL")
        else:
            total += t
            print(f"  [{mode_label}] Q{qnum:>2}: {t:.3f}s")
        results[qnum] = t

    print(f"  [{mode_label}] Subtotal: {total:.2f}s  "
          f"({sum(1 for v in results.values() if v is None)} timeouts)\n")
    return results


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    rewritten = get_rewritten_queries()
    pg_times  = load_existing_pg_times()

    # Restrict to queries we have C4 rewrites for AND existing PG times
    target = sorted(rewritten & set(pg_times.keys()))
    print(f"C4 Benchmark — {len(rewritten)} C4-rewritten queries, "
          f"{len(target)} with existing PG times\n")

    conn = psycopg2.connect(**DB)
    conn.autocommit = True

    # ── S² Baseline ──────────────────────────────────────────────────────────
    print("=" * 55)
    print("MODE: S² Baseline (original join order, JCL=1)")
    print("=" * 55)
    s2_results = run_all(
        conn, target, S2_DIR,
        ["SET join_collapse_limit=1", "SET from_collapse_limit=1"],
        "S²-Base"
    )

    # ── C4 Enhanced ───────────────────────────────────────────────────────────
    print("=" * 55)
    print("MODE: C4 Enhanced (selectivity order, JCL=1)")
    print("=" * 55)
    c4_results = run_all(
        conn, target, C4_DIR,
        ["SET join_collapse_limit=1", "SET from_collapse_limit=1"],
        "C4"
    )

    conn.close()

    # ── Save CSV ──────────────────────────────────────────────────────────────
    rows = []
    for qnum in target:
        pg_t  = pg_times.get(qnum)
        s2_t  = s2_results.get(qnum)
        c4_t  = c4_results.get(qnum)

        def speedup(a, b):
            return round(a / b, 4) if a and b else None

        rows.append({
            'query':        qnum,
            'pg_native_s':  pg_t,
            's2_base_s':    s2_t,
            'c4_s':         c4_t,
            'c4_vs_s2':     speedup(s2_t, c4_t),   # >1 means C4 faster
            'c4_vs_pg':     speedup(pg_t, c4_t),    # >1 means C4 faster than PG
            'c4_wins_s2':   (c4_t < s2_t - 0.01) if (c4_t and s2_t) else None,
            'c4_wins_pg':   (c4_t < pg_t - 0.01) if (c4_t and pg_t) else None,
        })

    with open(OUT_CSV, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader(); w.writerows(rows)

    # ── Summary ───────────────────────────────────────────────────────────────
    lines = []
    def p(s=''):
        print(s); lines.append(s)

    valid = [(r['pg_native_s'], r['s2_base_s'], r['c4_s'])
             for r in rows if r['pg_native_s'] and r['s2_base_s'] and r['c4_s']]

    pg_total  = sum(pg  for pg,  _,  _  in valid)
    s2_total  = sum(s2  for _,  s2,  _  in valid)
    c4_total  = sum(c4  for _,   _, c4  in valid)

    c4_beats_s2 = sum(1 for _, s2, c4 in valid if c4 < s2 - 0.01)
    c4_beats_pg = sum(1 for pg, _, c4 in valid if c4 < pg - 0.01)
    s2_tos = sum(1 for r in rows if r['s2_base_s'] is None)
    c4_tos = sum(1 for r in rows if r['c4_s']      is None)

    p("=" * 60)
    p("C4 BENCHMARK — Selectivity-Aware Cost Model Results")
    p("=" * 60)
    p(f"  Queries benchmarked: {len(target)} (C4-rewritten, non-indexed)")
    p(f"  Valid (no timeout): {len(valid)}")
    p()
    p(f"  {'Mode':<20} {'Total':>10}  {'Timeouts':>9}")
    p(f"  {'-'*42}")
    p(f"  {'PG Native':<20} {pg_total:>10.2f}s  {'(from CSV)':>9}")
    p(f"  {'S² Baseline':<20} {s2_total:>10.2f}s  {s2_tos:>9}")
    p(f"  {'C4 Enhanced':<20} {c4_total:>10.2f}s  {c4_tos:>9}")
    p()

    if s2_total > 0:
        delta    = s2_total - c4_total
        pct_s2   = delta / s2_total * 100
        p(f"  C4 vs S² Baseline: {delta:+.2f}s  ({pct_s2:+.1f}%)")
    if pg_total > 0:
        pct_pg   = (pg_total - c4_total) / pg_total * 100
        p(f"  C4 vs PG Native:   {pg_total-c4_total:+.2f}s  ({pct_pg:+.1f}%)")
    p()
    p(f"  C4 beats S² on: {c4_beats_s2}/{len(valid)} queries")
    p(f"  C4 beats PG on: {c4_beats_pg}/{len(valid)} queries")

    # Top 5 C4 wins over S²
    gains = [(r['query'], r['s2_base_s'], r['c4_s'],
              r['s2_base_s'] - r['c4_s'])
             for r in rows
             if r['s2_base_s'] and r['c4_s'] and r['c4_s'] < r['s2_base_s'] - 0.01]
    gains.sort(key=lambda x: -x[3])
    if gains:
        p()
        p("  Top C4 wins over S² baseline:")
        for qnum, s2, c4, saved in gains[:10]:
            ratio = s2 / c4
            p(f"    Q{qnum:<4} S²={s2:.3f}s  C4={c4:.3f}s  "
              f"saved={saved:.3f}s  ({ratio:.2f}× faster)")

    # Top 5 C4 regressions vs S²
    regress = [(r['query'], r['s2_base_s'], r['c4_s'],
                r['c4_s'] - r['s2_base_s'])
               for r in rows
               if r['s2_base_s'] and r['c4_s'] and r['c4_s'] > r['s2_base_s'] + 0.01]
    regress.sort(key=lambda x: -x[3])
    if regress:
        p()
        p("  C4 regressions vs S² (top 5):")
        for qnum, s2, c4, penalty in regress[:5]:
            p(f"    Q{qnum:<4} S²={s2:.3f}s  C4={c4:.3f}s  "
              f"slower by {penalty:.3f}s")

    p()
    p(f"  Saved: {OUT_CSV}")
    p("=" * 60)

    with open(OUT_TXT, 'w') as f:
        f.write('\n'.join(lines))
    print(f"\nSaved: {OUT_TXT}")


if __name__ == '__main__':
    main()
