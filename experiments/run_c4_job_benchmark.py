"""
C4 JOB Benchmark Runner
========================
Runs all 113 JOB queries in three modes (non-indexed only):
  1. PostgreSQL native  (join_collapse_limit=8)
  2. Simpli² baseline   (output-queries/, join_collapse_limit=1)
  3. Simpli² + C4       (output-queries-c4/, join_collapse_limit=1)

Outputs:
  results/c4_job_benchmark.csv   — per-query timing table
  results/c4_job_benchmark.txt   — summary comparison

Usage:
  conda run -n db-internals python experiments/run_c4_job_benchmark.py
"""

import os, sys, time, csv
import psycopg2

BASE        = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS_DIR = os.path.join(BASE, "results")
JOB_DIR     = os.path.join(BASE, "Simpli-Squared", "join-order-benchmark")
S2_DIR      = os.path.join(BASE, "Simpli-Squared", "output-queries-base")
C4_DIR      = os.path.join(BASE, "Simpli-Squared", "output-queries-c4")
CSV_OUT     = os.path.join(RESULTS_DIR, "c4_job_benchmark.csv")
TXT_OUT     = os.path.join(RESULTS_DIR, "c4_job_benchmark.txt")
LOG_OUT     = os.path.join(RESULTS_DIR, "c4_job_benchmark.log")

DB = {"dbname": "imdb", "user": os.environ.get("PGUSER", "postgres"), "host": os.environ.get("PGHOST", "localhost"),
      "port": int(os.environ.get("PGPORT", "5432")), "password": os.environ.get("PGPASSWORD", "postgres")}

TIMEOUT_MS  = 300_000   # 5 min per query
TIMEOUT_S   = 300.0

FILES = [
    '1a','1b','1c','1d','2a','2b','2c','2d','3a','3b','3c','4a','4b','4c',
    '5a','5b','5c','6a','6b','6c','6d','6e','6f','7a','7b','7c','8a','8b',
    '8c','8d','9a','9b','9c','9d','10a','10b','10c','11a','11b','11c','11d',
    '12a','12b','12c','13a','13b','13c','13d','14a','14b','14c','15a','15b',
    '15c','15d','16a','16b','16c','16d','17a','17b','17c','17d','17e','17f',
    '18a','18b','18c','19a','19b','19c','19d','20a','20b','20c','21a','21b',
    '21c','22a','22b','22c','22d','23a','23b','23c','24a','24b','25a','25b',
    '25c','26a','26b','26c','27a','27b','27c','28a','28b','28c','29a','29b',
    '29c','30a','30b','30c','31a','31b','31c','32a','32b','33a','33b','33c',
]


class TeeLogger:
    def __init__(self, path):
        self.f = open(path, 'w', buffering=1)

    def write(self, msg):
        self.f.write(msg)
        sys.stdout.write(msg)
        sys.stdout.flush()

    def close(self):
        self.f.close()


def run_query(conn, sql):
    """Returns (elapsed_s, count) or (None, None) on timeout/error."""
    try:
        cur = conn.cursor()
        cur.execute(f"SET statement_timeout = {TIMEOUT_MS};")
        t0 = time.time()
        cur.execute(sql)
        rows = cur.fetchall()
        elapsed = time.time() - t0
        cur.execute("RESET statement_timeout;")
        return elapsed, rows[0][0] if rows else 0
    except Exception as e:
        conn.rollback()
        return None, str(e)


def run_mode(conn, label, query_dir, log, collapse=1):
    """Run all queries, return list of (file, elapsed_or_None)."""
    cur = conn.cursor()
    cur.execute(f"SET from_collapse_limit = {collapse};")
    cur.execute(f"SET join_collapse_limit = {collapse};")

    results = {}
    total = 0.0
    timeouts = 0

    for f in FILES:
        path = os.path.join(query_dir, f"{f}.sql")
        if not os.path.exists(path):
            log.write(f"  [{label}] {f:>4}: MISSING\n")
            results[f] = None
            continue

        sql = open(path).read()
        log.write(f"  [{label}] {f:>4}: ")
        elapsed, info = run_query(conn, sql)
        if elapsed is None:
            log.write(f"TIMEOUT/ERROR  ({info})\n")
            results[f] = None
            timeouts += 1
        else:
            log.write(f"{elapsed:.3f}s\n")
            total += elapsed
            results[f] = elapsed

    # Penalty total: count timeouts as TIMEOUT_S each
    penalty = total + timeouts * TIMEOUT_S
    log.write(f"\n  [{label}] wall={total:.2f}s  timeouts={timeouts}  penalty={penalty:.2f}s\n\n")
    return results, total, timeouts, penalty


def main():
    os.makedirs(RESULTS_DIR, exist_ok=True)
    log = TeeLogger(LOG_OUT)

    log.write("C4 JOB Benchmark — Non-Indexed\n")
    log.write("=" * 60 + "\n\n")

    conn = psycopg2.connect(**DB)
    conn.autocommit = True

    # ── Mode 1: PG native ─────────────────────────────────────────────────────
    log.write("=" * 60 + "\n")
    log.write("MODE 1: PostgreSQL Native (join_collapse_limit=8)\n")
    log.write("=" * 60 + "\n")
    pg_res, pg_wall, pg_to, pg_pen = run_mode(conn, "PG", JOB_DIR, log, collapse=8)

    # ── Mode 2: Simpli² baseline ──────────────────────────────────────────────
    log.write("=" * 60 + "\n")
    log.write("MODE 2: Simpli² Baseline comma-style (join_collapse_limit=1)\n")
    log.write("=" * 60 + "\n")
    s2_res, s2_wall, s2_to, s2_pen = run_mode(conn, "S2", S2_DIR, log, collapse=1)

    # ── Mode 3: Simpli² + C4 ─────────────────────────────────────────────────
    log.write("=" * 60 + "\n")
    log.write("MODE 3: Simpli² + C4 Selectivity (join_collapse_limit=1)\n")
    log.write("=" * 60 + "\n")
    c4_res, c4_wall, c4_to, c4_pen = run_mode(conn, "C4", C4_DIR, log, collapse=1)

    conn.close()

    # ── Per-query CSV ─────────────────────────────────────────────────────────
    rows = []
    for f in FILES:
        pg = pg_res.get(f)
        s2 = s2_res.get(f)
        c4 = c4_res.get(f)
        c4_vs_s2 = round(s2 / c4, 4) if s2 and c4 else None
        c4_vs_pg = round(pg / c4, 4) if pg and c4 else None
        rows.append({
            'query':       f,
            'pg_s':        round(pg, 4) if pg else '',
            's2_s':        round(s2, 4) if s2 else '',
            'c4_s':        round(c4, 4) if c4 else '',
            'c4_vs_s2':    c4_vs_s2 if c4_vs_s2 else '',
            'c4_vs_pg':    c4_vs_pg if c4_vs_pg else '',
            'c4_beats_s2': (c4 < s2) if (s2 and c4) else '',
            'c4_beats_pg': (c4 < pg) if (pg and c4) else '',
        })

    with open(CSV_OUT, 'w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    # ── Summary stats ─────────────────────────────────────────────────────────
    valid = [(f, pg_res[f], s2_res[f], c4_res[f])
             for f in FILES
             if pg_res.get(f) and s2_res.get(f) and c4_res.get(f)]

    c4_beats_s2 = sum(1 for _, _, s2, c4 in valid if c4 < s2)
    c4_beats_pg = sum(1 for _, pg, _, c4 in valid if c4 < pg)
    s2_beats_pg = sum(1 for _, pg, s2, _ in valid if s2 < pg)
    total_valid = len(valid)

    c4_saving_vs_s2 = sum(s2 - c4 for _, _, s2, c4 in valid if c4 < s2)
    c4_saving_vs_pg = sum(pg - c4 for _, pg, _, c4 in valid if c4 < pg)

    lines = []
    def p(s=''):
        print(s); lines.append(s)

    p("=" * 65)
    p("C4 JOB BENCHMARK — Non-Indexed")
    p("=" * 65)
    p()
    p(f"  {'Mode':<28} {'Wall (s)':>10}  {'Timeouts':>9}  {'Penalty (s)':>12}")
    p(f"  {'-'*61}")
    p(f"  {'PostgreSQL native':<28} {pg_wall:>10.2f}  {pg_to:>9}  {pg_pen:>12.2f}")
    p(f"  {'Simpli² baseline':<28} {s2_wall:>10.2f}  {s2_to:>9}  {s2_pen:>12.2f}")
    p(f"  {'Simpli² + C4':<28} {c4_wall:>10.2f}  {c4_to:>9}  {c4_pen:>12.2f}")
    p()
    p(f"  Valid query pairs (all three ran): {total_valid}/113")
    p()
    p(f"  C4 beats Simpli² baseline: {c4_beats_s2}/{total_valid} queries  ({c4_saving_vs_s2:.2f}s saved)")
    p(f"  C4 beats PostgreSQL:       {c4_beats_pg}/{total_valid} queries  ({c4_saving_vs_pg:.2f}s saved)")
    p(f"  S² beats PostgreSQL:       {s2_beats_pg}/{total_valid} queries")
    p()
    p("─" * 65)
    p("  Penalty totals (300s per timeout):")
    p(f"    PG native:        {pg_pen:.2f}s")
    p(f"    Simpli² baseline: {s2_pen:.2f}s  ({(pg_pen-s2_pen)/pg_pen*100:+.1f}% vs PG)")
    p(f"    Simpli² + C4:     {c4_pen:.2f}s  ({(pg_pen-c4_pen)/pg_pen*100:+.1f}% vs PG,  "
      f"{(s2_pen-c4_pen)/s2_pen*100:+.1f}% vs S²)")
    p("=" * 65)

    with open(TXT_OUT, 'w') as f:
        f.write('\n'.join(lines))

    log.write(f"\nSaved:\n  {CSV_OUT}\n  {TXT_OUT}\n  {LOG_OUT}\n")
    log.close()


if __name__ == '__main__':
    main()
