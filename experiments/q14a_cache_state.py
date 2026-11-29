#!/usr/bin/env python3
"""
Capture EXPLAIN ANALYZE for Q14a (Simpli²-rewritten) in two distinct
cache states to identify the plan-mechanism difference observed between
single-trial (1.37s) and multi-trial (83.1s).

State A — multi-trial regime: warm Q14a only.
  Reset to a clean session, prewarm just Q14a's tables, run.

State B — single-trial regime: warm after PG-Native sweep over JOB.
  Run Q14a in PG-Native (collapse=8) mode for queries 1a..14a, then
  switch to Simpli² mode (collapse=1) and run Q14a.

Output: notes/q14a_cache_state.txt
"""

import os, time, re
import psycopg2

BASE  = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
JOB_DIR     = os.path.join(BASE, "Simpli-Squared/join-order-benchmark")
SIMPLI2_DIR = os.path.join(BASE, "Simpli-Squared/output-queries")
OUT   = os.path.join(BASE, "notes/q14a_cache_state.txt")

# JOB query order (subset to run before Q14a in state B)
JOB_ORDER_TO_14A = [
    '1a','1b','1c','1d','2a','2b','2c','2d','3a','3b','3c','4a','4b','4c',
    '5a','5b','5c','6a','6b','6c','6d','6e','6f','7a','7b','7c','8a','8b',
    '8c','8d','9a','9b','9c','9d','10a','10b','10c','11a','11b','11c','11d',
    '12a','12b','12c','13a','13b','13c','13d',
]


def read_query(folder, qid):
    path = os.path.join(folder, qid + ".sql")
    return open(path).read()


def reset_session(conn):
    cur = conn.cursor()
    cur.execute("DISCARD ALL;")


def explain_analyze(conn, sql, settings, label):
    cur = conn.cursor()
    for s in settings:
        cur.execute(s)
    cur.execute("SET statement_timeout = 300000")
    t0 = time.time()
    cur.execute("EXPLAIN (ANALYZE, BUFFERS) " + sql)
    plan = "\n".join(r[0] for r in cur.fetchall())
    elapsed = time.time() - t0
    cur.execute("RESET statement_timeout")
    return elapsed, plan


def run_query(conn, sql, settings):
    """Execute query (no EXPLAIN) just to warm cache."""
    cur = conn.cursor()
    for s in settings:
        cur.execute(s)
    cur.execute("SET statement_timeout = 300000")
    try:
        cur.execute(sql)
        cur.fetchall()
    except Exception:
        conn.rollback()
    cur.execute("RESET statement_timeout")


def main():
    out_lines = [
        "Q14a CACHE-STATE EXPLAIN ANALYZE",
        "=" * 70,
        "",
        "Q14a (Simpli²-rewritten) shows multi-trial median 83.1s vs",
        "single-trial 1.37s — a 60× difference. We capture the plan",
        "in two distinct cache states to identify the mechanism.",
        "",
        "State A: 'multi-trial regime' — fresh PG session, only 1a..13d",
        "         and 14a have run in this session.",
        "State B: 'single-trial regime' — fresh PG session, all 113",
        "         JOB queries have run in PG-Native mode first, then",
        "         queries 1a..13d in S² mode, then 14a.",
        "",
    ]

    s2_settings = ["SET from_collapse_limit = 1", "SET join_collapse_limit = 1"]
    pg_settings = ["SET from_collapse_limit = 8", "SET join_collapse_limit = 8"]
    q14a_s2 = read_query(SIMPLI2_DIR, '14a')

    # ── State A: multi-trial regime ────────────────────────────────
    out_lines += ["─" * 70, "STATE A — multi-trial regime", "─" * 70, ""]
    conn = psycopg2.connect(dbname="imdb", user=os.environ.get("PGUSER", "postgres"), password=os.environ.get("PGPASSWORD", "postgres"),
                            host=os.environ.get("PGHOST", "localhost"), port=int(os.environ.get("PGPORT", "5432")))
    conn.autocommit = True
    reset_session(conn)
    # Warm-up by running 1a..13d (in S² mode) once each
    for qid in JOB_ORDER_TO_14A:
        run_query(conn, read_query(SIMPLI2_DIR, qid), s2_settings)
    # Now run 14a once for warm-up, then EXPLAIN ANALYZE on second run
    run_query(conn, q14a_s2, s2_settings)
    elapsed, plan = explain_analyze(conn, q14a_s2, s2_settings, "state-A")
    out_lines += [f"  EXPLAIN ANALYZE elapsed: {elapsed:.2f}s",
                  "", plan, ""]
    conn.close()

    # ── State B: single-trial regime ──────────────────────────────
    out_lines += ["─" * 70, "STATE B — single-trial regime",
                  "         (113 PG-Native queries first, then 1a..13d S²)",
                  "─" * 70, ""]
    conn = psycopg2.connect(dbname="imdb", user=os.environ.get("PGUSER", "postgres"), password=os.environ.get("PGPASSWORD", "postgres"),
                            host=os.environ.get("PGHOST", "localhost"), port=int(os.environ.get("PGPORT", "5432")))
    conn.autocommit = True
    reset_session(conn)
    # Run all 113 JOB queries via PG-Native first (collapse=8)
    job_full = JOB_ORDER_TO_14A + ['14a','14b','14c','15a','15b','15c','15d',
        '16a','16b','16c','16d','17a','17b','17c','17d','17e','17f',
        '18a','18b','18c','19a','19b','19c','19d','20a','20b','20c',
        '21a','21b','21c','22a','22b','22c','22d','23a','23b','23c',
        '24a','24b','25a','25b','25c','26a','26b','26c','27a','27b','27c',
        '28a','28b','28c','29a','29b','29c','30a','30b','30c','31a','31b','31c',
        '32a','32b','33a','33b','33c']
    for qid in job_full:
        run_query(conn, read_query(JOB_DIR, qid), pg_settings)
    # Then S² mode 1a..13d
    for qid in JOB_ORDER_TO_14A:
        run_query(conn, read_query(SIMPLI2_DIR, qid), s2_settings)
    # Then warm-up 14a, then EXPLAIN ANALYZE 14a
    run_query(conn, q14a_s2, s2_settings)
    elapsed, plan = explain_analyze(conn, q14a_s2, s2_settings, "state-B")
    out_lines += [f"  EXPLAIN ANALYZE elapsed: {elapsed:.2f}s",
                  "", plan, ""]
    conn.close()

    # ── Save ──────────────────────────────────────────────────────
    out_lines += ["─" * 70, "INTERPRETATION", "─" * 70, "",
                  "Compare the two plans above. Differences to look for:",
                  "  - Choice of physical join (Hash Join vs Nested Loop)",
                  "  - Build side vs probe side ordering",
                  "  - Parallel workers used (Gather node)",
                  "  - Buffer hit rate (BUFFERS clause shows shared hit/read)",
                  "",
                  "If buffer hit rate differs but plan structure is identical,",
                  "then PG re-uses the same plan in both states and the wall-clock",
                  "difference is purely buffer-read latency.",
                  "",
                  "If plan structure differs (e.g., different join algorithm),",
                  "then PG's planner chose differently due to evolving session",
                  "statistics; this is the more interesting failure mode.",
                  ]

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        f.write("\n".join(out_lines) + "\n")
    print(f"Wrote: {OUT}")


if __name__ == "__main__":
    main()
