"""
TPC-DS Benchmark Runner
Runs all 99 TPC-DS queries in two modes:
  1. PostgreSQL native optimizer  (join_collapse_limit=8)
  2. Simpli-Squared rewritten     (join_collapse_limit=1)
     - Rewritten queries for non-CTE queries (from tpcds/output-queries/)
     - Original queries used for CTE queries (Simpli² can't rewrite CTEs)

Usage:
  conda run -n db-internals python experiments/run_tpcds_benchmark.py nonindexed
  conda run -n db-internals python experiments/run_tpcds_benchmark.py indexed

The 'indexed' scenario requires FK indexes to already be applied:
  psql -U postgres -d tpcds -f tpcds/fkindexes.sql
"""

import psycopg2, os, time, csv, sys, re

class Logger:
    def __init__(self, path):
        self.f = open(path, "w", buffering=1)
    def write(self, msg):
        self.f.write(msg)
        sys.stdout.write(msg)
    def flush(self):
        self.f.flush()

LOG = None

DB_CONFIG = {
    "dbname": "tpcds", "user": os.environ.get("PGUSER", "postgres"), "password": os.environ.get("PGPASSWORD", "postgres"),
    "host": os.environ.get("PGHOST", "localhost"), "port": int(os.environ.get("PGPORT", "5432")),
}

BASE              = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
QUERY_DIR         = os.path.join(BASE, "tpcds/queries")
SIMPLI2_QUERY_DIR = os.path.join(BASE, "tpcds/output-queries")
RESULTS_DIR       = os.path.join(BASE, "results")

QUERY_TIMEOUT_SEC = 300  # 5 min per query max

# Queries with CTEs — Simpli² runs original SQL (no rewriting)
CTE_QUERIES = {1,2,4,5,11,14,23,24,30,31,33,39,47,54,56,57,58,59,60,64,74,77,78,80,81,83,95,97}


def run_query(conn, sql):
    try:
        cur = conn.cursor()
        cur.execute(f"SET statement_timeout = {QUERY_TIMEOUT_SEC * 1000};")
        t0 = time.time()
        cur.execute(sql)
        cur.fetchall()
        elapsed = time.time() - t0
        cur.execute("RESET statement_timeout;")
        return elapsed
    except Exception as e:
        conn.rollback()
        return None


def run_mode(conn, label, files_map, pg_settings):
    """Run all queries. files_map = {qnum: sql_path}"""
    results = []
    cur = conn.cursor()
    for setting in pg_settings:
        cur.execute(setting)
    conn.commit()

    total, errors = 0.0, 0
    for qnum in sorted(files_map.keys()):
        path = files_map[qnum]
        if not os.path.exists(path):
            LOG.write(f"  [{label}] query{qnum} MISSING\n")
            results.append({"query": qnum, "elapsed": None, "error": "missing"})
            errors += 1
            continue

        sql = open(path).read()
        # Strip Simpli² comment header if present
        sql_clean = re.sub(r'^--.*\n', '', sql, count=1)

        LOG.write(f"  [{label}] query{qnum:>2} ... ")
        elapsed = run_query(conn, sql_clean)

        if elapsed is None:
            LOG.write("FAILED/TIMEOUT\n")
            results.append({"query": qnum, "elapsed": None, "error": "failed"})
            errors += 1
        else:
            total += elapsed
            cte_note = " [CTE-native]" if (label == "Simpli²" and qnum in CTE_QUERIES) else ""
            LOG.write(f"{elapsed:.2f}s{cte_note}\n")
            results.append({"query": qnum, "elapsed": round(elapsed, 4), "error": None})

    LOG.write(f"\n  [{label}] Total: {total:.2f}s  |  Errors: {errors}/{len(files_map)}\n\n")
    return results, total


def main():
    global LOG
    scenario = sys.argv[1] if len(sys.argv) > 1 else "nonindexed"
    if scenario not in ("nonindexed", "indexed"):
        print("Usage: python run_tpcds_benchmark.py [nonindexed|indexed]")
        sys.exit(1)

    os.makedirs(RESULTS_DIR, exist_ok=True)
    os.makedirs(os.path.join(RESULTS_DIR, "logs"), exist_ok=True)
    log_path = os.path.join(RESULTS_DIR, "logs", f"tpcds_benchmark_{scenario}.log")
    LOG = Logger(log_path)

    LOG.write(f"TPC-DS Benchmark — scenario: {scenario}\n")
    LOG.write("Connecting to PostgreSQL (tpcds database)...\n")
    conn = psycopg2.connect(**DB_CONFIG)
    conn.autocommit = True

    # Build file maps
    native_files  = {}
    simpli2_files = {}
    for i in range(1, 100):
        native_path = os.path.join(QUERY_DIR, f"query{i}.sql")
        if os.path.exists(native_path):
            native_files[i] = native_path
        # Simpli²: use rewritten query; for CTEs, fall back to original
        simpli2_path = os.path.join(SIMPLI2_QUERY_DIR, f"query{i}.sql")
        if os.path.exists(simpli2_path):
            simpli2_files[i] = simpli2_path
        elif os.path.exists(native_path):
            simpli2_files[i] = native_path  # fallback

    LOG.write(f"  Native queries:  {len(native_files)}\n")
    LOG.write(f"  Simpli² queries: {len(simpli2_files)} "
              f"({len(CTE_QUERIES)} CTE queries run natively)\n\n")

    # ── Native PG run ─────────────────────────────────────────────────────────
    LOG.write("=" * 60 + "\n")
    LOG.write("MODE 1: PostgreSQL Native Optimizer\n")
    LOG.write("=" * 60 + "\n")
    native_results, native_total = run_mode(
        conn, "PG-Native", native_files,
        ["SET from_collapse_limit = 8", "SET join_collapse_limit = 8"]
    )

    # ── Simpli² run ───────────────────────────────────────────────────────────
    LOG.write("=" * 60 + "\n")
    LOG.write("MODE 2: Simpli-Squared Rewritten Queries\n")
    LOG.write("=" * 60 + "\n")
    simpli2_results, simpli2_total = run_mode(
        conn, "Simpli²", simpli2_files,
        ["SET from_collapse_limit = 1", "SET join_collapse_limit = 1"]
    )
    conn.close()

    # ── Write CSV ─────────────────────────────────────────────────────────────
    csv_path = os.path.join(RESULTS_DIR, f"tpcds_results_{scenario}.csv")
    n_map = {r["query"]: r for r in native_results}
    s_map = {r["query"]: r for r in simpli2_results}

    with open(csv_path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["query", "pg_native_s", "simpli2_s", "speedup",
                         "simpli2_wins", "cte_query"])
        for qnum in sorted(set(n_map) | set(s_map)):
            pg_t  = n_map.get(qnum, {}).get("elapsed")
            s2_t  = s_map.get(qnum, {}).get("elapsed")
            is_cte = qnum in CTE_QUERIES
            if pg_t and s2_t:
                speedup = round(pg_t / s2_t, 4)
                wins = s2_t < pg_t
            else:
                speedup, wins = None, None
            writer.writerow([qnum, pg_t, s2_t, speedup, wins, is_cte])

    LOG.write(f"Results saved to: {csv_path}\n")

    # ── Summary ───────────────────────────────────────────────────────────────
    LOG.write("\n" + "=" * 60 + "\n")
    LOG.write("SUMMARY\n")
    LOG.write("=" * 60 + "\n")
    LOG.write(f"  Scenario                : {scenario}\n")
    LOG.write(f"  PostgreSQL native total : {native_total:.2f}s\n")
    LOG.write(f"  Simpli-Squared total    : {simpli2_total:.2f}s\n")
    if native_total > 0:
        pct = (native_total - simpli2_total) / native_total * 100
        LOG.write(f"  Simpli² speedup         : {pct:+.1f}%\n")

    valid = [(n_map[q]["elapsed"], s_map[q]["elapsed"])
             for q in n_map if n_map[q]["elapsed"] and s_map.get(q, {}).get("elapsed")]
    wins = sum(1 for pg, s2 in valid if s2 < pg)
    LOG.write(f"  Simpli² wins on         : {wins}/{len(valid)} valid queries\n")
    cte_valid = sum(1 for q in n_map if n_map[q]["elapsed"] and q in CTE_QUERIES)
    LOG.write(f"  CTE queries (native-only): {cte_valid}\n")
    LOG.write("=" * 60 + "\n")


if __name__ == "__main__":
    main()
