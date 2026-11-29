"""
Simpli-Squared Benchmark Runner
Runs all JOB queries in two modes:
  1. PostgreSQL native optimizer
  2. Simpli-Squared rewritten queries
Records per-query timing and writes results to CSV.
Usage:
  conda run -n db-internals python run_benchmark.py
"""

import psycopg2
import os
import time
import csv
import sys

# Unbuffered log writer — flushes after every line so tail -f works
class Logger:
    def __init__(self, path):
        self.f = open(path, "w", buffering=1)  # line-buffered
    def write(self, msg):
        self.f.write(msg)
        sys.stdout.write(msg)
    def flush(self):
        self.f.flush()

LOG = None  # set in main()

# ── Config ──────────────────────────────────────────────────────────────────
DB_CONFIG = {
    "dbname": "imdb",
    "user": os.environ.get("PGUSER", "postgres"),
    "password": os.environ.get("PGPASSWORD", "postgres"),
    "host": os.environ.get("PGHOST", "localhost"),
    "port": int(os.environ.get("PGPORT", "5432")),
}

BASE = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
JOB_QUERY_DIR = os.path.join(BASE, "Simpli-Squared/join-order-benchmark")
SIMPLI2_QUERY_DIR = os.path.join(BASE, "Simpli-Squared/output-queries")
RESULTS_DIR = os.path.join(BASE, "results")

# All 113 JOB query files (same order as original repo)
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

QUERY_TIMEOUT_SEC = 300  # 5 min per query max


def run_query(conn, sql, timeout_ms=QUERY_TIMEOUT_SEC * 1000):
    """Execute sql, return (elapsed_seconds, row_count). Returns None on error/timeout."""
    try:
        cur = conn.cursor()
        cur.execute(f"SET statement_timeout = {timeout_ms};")
        t0 = time.time()
        cur.execute(sql)
        rows = cur.fetchall()
        elapsed = time.time() - t0
        cur.execute("RESET statement_timeout;")
        return elapsed, rows[0][0] if rows else None
    except Exception as e:
        conn.rollback()
        print(f"    ERROR: {e}")
        return None, None


def run_mode(conn, label, query_dir, files, pg_settings=None):
    """Run all queries in query_dir, return list of {file, elapsed, result}."""
    results = []
    if pg_settings:
        cur = conn.cursor()
        for setting in pg_settings:
            cur.execute(setting)
        conn.commit()

    total = 0.0
    errors = 0
    for f in files:
        path = os.path.join(query_dir, f + ".sql")
        if not os.path.exists(path):
            LOG.write(f"  [{label}] MISSING: {path}\n")
            results.append({"file": f, "elapsed": None, "result": None, "error": "missing"})
            errors += 1
            continue

        sql = open(path).read()
        LOG.write(f"  [{label}] {f} ... ")
        elapsed, result = run_query(conn, sql)
        if elapsed is None:
            LOG.write("FAILED\n")
            results.append({"file": f, "elapsed": None, "result": None, "error": "failed"})
            errors += 1
        else:
            total += elapsed
            LOG.write(f"{elapsed:.2f}s  (result={result})\n")
            results.append({"file": f, "elapsed": round(elapsed, 4), "result": result, "error": None})

    LOG.write(f"\n  [{label}] Total: {total:.2f}s  |  Errors: {errors}/{len(files)}\n\n")
    return results, total


def main():
    global LOG
    os.makedirs(RESULTS_DIR, exist_ok=True)
    scenario = sys.argv[1] if len(sys.argv) > 1 else "nonindexed"
    os.makedirs(os.path.join(RESULTS_DIR, "logs"), exist_ok=True)
    LOG = Logger(os.path.join(RESULTS_DIR, "logs", f"benchmark_{scenario}.log"))

    LOG.write("Connecting to PostgreSQL...\n")
    conn = psycopg2.connect(**DB_CONFIG)
    conn.autocommit = True

    # ── Native PostgreSQL run ─────────────────────────────────────────────
    LOG.write("\n" + "="*60 + "\n")
    LOG.write("MODE 1: PostgreSQL Native Optimizer\n")
    LOG.write("="*60 + "\n")
    native_results, native_total = run_mode(
        conn,
        label="PG-Native",
        query_dir=JOB_QUERY_DIR,
        files=FILES,
        pg_settings=[
            "SET from_collapse_limit = 8",
            "SET join_collapse_limit = 8",
        ]
    )

    # ── Simpli-Squared run ────────────────────────────────────────────────
    LOG.write("\n" + "="*60 + "\n")
    LOG.write("MODE 2: Simpli-Squared Rewritten Queries\n")
    LOG.write("="*60 + "\n")
    simpli2_results, simpli2_total = run_mode(
        conn,
        label="Simpli²",
        query_dir=SIMPLI2_QUERY_DIR,
        files=FILES,
        pg_settings=[
            "SET from_collapse_limit = 1",
            "SET join_collapse_limit = 1",
        ]
    )

    conn.close()

    # ── Write per-query CSV ───────────────────────────────────────────────
    csv_path = os.path.join(RESULTS_DIR, f"job_results_{scenario}.csv")
    with open(csv_path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["query", "pg_native_s", "simpli2_s", "speedup", "simpli2_wins"])
        for n, s in zip(native_results, simpli2_results):
            assert n["file"] == s["file"]
            pg_t = n["elapsed"]
            s2_t = s["elapsed"]
            if pg_t and s2_t:
                speedup = round(pg_t / s2_t, 4)
                wins = s2_t < pg_t
            else:
                speedup = None
                wins = None
            writer.writerow([n["file"], pg_t, s2_t, speedup, wins])

    LOG.write(f"\nResults saved to: {csv_path}\n")

    # ── Summary ───────────────────────────────────────────────────────────
    LOG.write("\n" + "="*60 + "\n")
    LOG.write("SUMMARY\n")
    LOG.write("="*60 + "\n")
    LOG.write(f"  PostgreSQL native total : {native_total:.2f}s\n")
    LOG.write(f"  Simpli-Squared total    : {simpli2_total:.2f}s\n")
    if native_total > 0:
        pct = (native_total - simpli2_total) / native_total * 100
        LOG.write(f"  Simpli² speedup         : {pct:+.1f}%\n")
        LOG.write(f"  (paper target: ~20% faster, native ~350s, simpli² ~285s)\n")

    wins = sum(1 for n, s in zip(native_results, simpli2_results)
               if n["elapsed"] and s["elapsed"] and s["elapsed"] < n["elapsed"])
    total_valid = sum(1 for n, s in zip(native_results, simpli2_results)
                      if n["elapsed"] and s["elapsed"])
    LOG.write(f"  Simpli² wins on         : {wins}/{total_valid} queries\n")
    LOG.write("="*60 + "\n")


if __name__ == "__main__":
    main()
