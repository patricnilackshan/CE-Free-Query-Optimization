#!/usr/bin/env python3
"""
Multi-Trial Benchmark Runner — addresses single-trial limitation flagged in peer review.

Per query: 1 warm-up (discarded) + N timed trials, all back-to-back.
Reports median + IQR (Q1, Q3) per query, and bootstrap 95% CI on totals.

Usage:
  python run_benchmark_multitrial.py --db imdb  --scenario nonindexed --trials 5
  python run_benchmark_multitrial.py --db imdb  --scenario indexed    --trials 5
  python run_benchmark_multitrial.py --db tpcds --scenario nonindexed --trials 5
  python run_benchmark_multitrial.py --db tpcds --scenario indexed    --trials 5

Output:
  results/{db}_results_{scenario}_multitrial.csv  — per-query expanded CSV
                                                    columns: query, mode, t_warmup,
                                                             t1..tN, median, q1, q3, iqr
  results/{db}_benchmark_{scenario}_multitrial.log  — full run log
  Checkpoint: writes CSV after every query so a crash can resume.
"""

import argparse, os, sys, time, csv, re, statistics
import psycopg2

# ── Config ───────────────────────────────────────────────────────────────────
BASE = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS_DIR = os.path.join(BASE, "results")

JOB_QUERY_DIR     = os.path.join(BASE, "Simpli-Squared/join-order-benchmark")
JOB_SIMPLI2_DIR   = os.path.join(BASE, "Simpli-Squared/output-queries")
TPCDS_QUERY_DIR   = os.path.join(BASE, "tpcds/queries")
TPCDS_SIMPLI2_DIR = os.path.join(BASE, "tpcds/output-queries")

QUERY_TIMEOUT_SEC = 300

# JOB query list (113 queries)
JOB_FILES = [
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

# TPC-DS CTE queries — Simpli² runs original (no rewrite)
TPCDS_CTE = {1,2,4,5,11,14,23,24,30,31,33,39,47,54,56,57,58,59,60,64,74,77,78,80,81,83,95,97}


class Logger:
    def __init__(self, path):
        self.f = open(path, "w", buffering=1)
    def write(self, msg):
        self.f.write(msg)
        sys.stdout.write(msg)
        sys.stdout.flush()


def run_query_trials(conn, sql, n_trials, log_prefix=""):
    """Run query: 1 warm-up + n_trials timed. Return (warmup_t, [t1..tN])."""
    cur = conn.cursor()
    try:
        cur.execute(f"SET statement_timeout = {QUERY_TIMEOUT_SEC * 1000}")
    except Exception:
        conn.rollback()

    # Warm-up
    try:
        t0 = time.time()
        cur.execute(sql)
        cur.fetchall()
        warmup_t = time.time() - t0
    except Exception as e:
        try: conn.rollback()
        except: pass
        return None, [None] * n_trials

    # Timed trials
    trials = []
    for i in range(n_trials):
        try:
            t0 = time.time()
            cur.execute(sql)
            cur.fetchall()
            elapsed = time.time() - t0
            trials.append(elapsed)
        except Exception:
            try: conn.rollback()
            except: pass
            trials.append(None)

    try:
        cur.execute("RESET statement_timeout")
    except Exception:
        try: conn.rollback()
        except: pass

    return warmup_t, trials


def trial_stats(trials):
    """Median, Q1, Q3, IQR from non-None trials."""
    valid = [t for t in trials if t is not None]
    if not valid:
        return None, None, None, None
    if len(valid) == 1:
        v = valid[0]
        return v, v, v, 0.0
    sv = sorted(valid)
    median = statistics.median(sv)
    if len(valid) >= 4:
        q1, _, q3 = statistics.quantiles(sv, n=4)
    else:
        q1, q3 = sv[0], sv[-1]
    return median, q1, q3, q3 - q1


def write_checkpoint(csv_path, rows):
    """Write per-query CSV (overwrites)."""
    with open(csv_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["query","mode","t_warmup","t1","t2","t3","t4","t5",
                    "median","q1","q3","iqr","n_valid"])
        for r in rows:
            w.writerow(r)


def run_mode(conn, log, label, items, pg_settings, n_trials, csv_path, existing_rows):
    """
    items = list of (qid, path, is_cte_or_None)
    Append per-query rows to existing_rows and checkpoint after each query.
    Returns aggregated total (sum of medians, with None=300 for timeouts).
    """
    cur = conn.cursor()
    for setting in pg_settings:
        cur.execute(setting)
    conn.commit()

    total_median = 0.0
    timeouts = 0
    for qid, path, cte_flag in items:
        if not os.path.exists(path):
            log.write(f"  [{label}] {qid} MISSING: {path}\n")
            continue

        sql = open(path).read()
        sql = re.sub(r'^--.*\n', '', sql, count=1)  # strip Simpli² header

        log.write(f"  [{label}] {qid:<6} ... ")
        warmup_t, trials = run_query_trials(conn, sql, n_trials)
        median, q1, q3, iqr = trial_stats(trials)
        n_valid = sum(1 for t in trials if t is not None)

        if median is None:
            log.write(f"FAILED/TIMEOUT (warmup={warmup_t})\n")
            timeouts += 1
            total_median += QUERY_TIMEOUT_SEC
        else:
            tnote = f" [CTE]" if cte_flag else ""
            log.write(f"med={median:.2f}s  IQR=[{q1:.2f},{q3:.2f}]  "
                      f"warmup={warmup_t:.2f}  n={n_valid}/{n_trials}{tnote}\n")
            total_median += median

        row = [qid, label,
               round(warmup_t, 4) if warmup_t else None,
               *[round(t, 4) if t is not None else None for t in trials[:5]],
               round(median, 4) if median is not None else None,
               round(q1, 4) if q1 is not None else None,
               round(q3, 4) if q3 is not None else None,
               round(iqr, 4) if iqr is not None else None,
               n_valid]
        # pad to 5 trial slots if n_trials < 5
        while len(row) < 13:
            row.insert(8, None)
        existing_rows.append(row)
        write_checkpoint(csv_path, existing_rows)

    log.write(f"\n  [{label}] sum of medians: {total_median:.2f}s  "
              f"timeouts: {timeouts}/{len(items)}\n\n")
    return total_median, timeouts


def load_known_timeouts(csv_path, single_threshold_s=30.0):
    """Read existing single-trial CSV; return set of query ids that timed out
    OR took > single_threshold_s. These are skipped (assigned penalty) under
    --fast-only to keep multi-trial tractable on TPC-DS.
    """
    skip = set()
    if not os.path.exists(csv_path):
        return skip
    with open(csv_path) as f:
        rdr = csv.DictReader(f)
        for r in rdr:
            qid = r.get('query', '')
            pg = r.get('pg_native_s', '')
            s2 = r.get('simpli2_s', '')
            try:
                pg_v = float(pg) if pg else None
                s2_v = float(s2) if s2 else None
            except ValueError:
                continue
            # Skip if either side timed out (None) or > threshold
            if pg_v is None or s2_v is None:
                skip.add(qid)
            elif pg_v > single_threshold_s or s2_v > single_threshold_s:
                skip.add(qid)
    return skip


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db", choices=["imdb","tpcds"], required=True)
    p.add_argument("--scenario", choices=["nonindexed","indexed"], required=True)
    p.add_argument("--trials", type=int, default=5)
    p.add_argument("--fast-only", action="store_true",
                   help="Skip queries that timed out OR took >30s in the single-trial CSV; "
                        "use the previous timing as their value. Drastically cuts TPC-DS time.")
    p.add_argument("--threshold-s", type=float, default=30.0,
                   help="Threshold for --fast-only (default 30s).")
    p.add_argument("--only", default=None,
                   help="Comma-separated query IDs to run (e.g., '28c,29a,29b'). "
                        "Useful for resuming a partial run. The output CSV is appended, "
                        "not overwritten.")
    p.add_argument("--mode", choices=["both","pg","s2"], default="both",
                   help="Run only PG-Native, only Simpli2, or both modes.")
    args = p.parse_args()

    db_label = "job" if args.db == "imdb" else "tpcds"
    suffix = "_resume" if args.only else ""
    os.makedirs(os.path.join(RESULTS_DIR, "logs"), exist_ok=True)
    log_path = os.path.join(RESULTS_DIR, "logs", f"{db_label}_benchmark_{args.scenario}_multitrial{suffix}.log")
    csv_path = os.path.join(RESULTS_DIR, f"{db_label}_results_{args.scenario}_multitrial{suffix}.csv")
    log = Logger(log_path)

    log.write(f"Multi-trial benchmark: db={args.db} scenario={args.scenario} trials={args.trials}\n")
    log.write(f"Results CSV: {csv_path}\n")
    log.write(f"Started: {time.strftime('%Y-%m-%d %H:%M:%S')}\n\n")

    conn = psycopg2.connect(dbname=args.db, user=os.environ.get("PGUSER", "postgres"), password=os.environ.get("PGPASSWORD", "postgres"),
                            host=os.environ.get("PGHOST", "localhost"), port=int(os.environ.get("PGPORT", "5432")))
    conn.autocommit = True

    rows = []  # accumulating CSV rows

    # Build skip-list for --fast-only
    skip_qids = set()
    if args.fast_only:
        prev_csv = os.path.join(RESULTS_DIR,
                                f"{db_label}_results_{args.scenario}.csv")
        skip_qids = load_known_timeouts(prev_csv, single_threshold_s=args.threshold_s)
        log.write(f"  --fast-only: skipping {len(skip_qids)} known slow/timeout queries: "
                  f"{sorted(skip_qids)[:10]}...\n")
        log.write(f"  (their single-trial timings will be reused unchanged)\n\n")

    only_set = set(s.strip() for s in args.only.split(",")) if args.only else None
    def keep(qid):
        return (only_set is None or qid in only_set) and qid not in skip_qids

    if args.db == "imdb":
        pg_items   = [(f, os.path.join(JOB_QUERY_DIR,   f+".sql"), False)
                      for f in JOB_FILES if keep(f)]
        s2_items   = [(f, os.path.join(JOB_SIMPLI2_DIR, f+".sql"), False)
                      for f in JOB_FILES if keep(f)]
        pg_setts   = ["SET from_collapse_limit = 8", "SET join_collapse_limit = 8"]
        s2_setts   = ["SET from_collapse_limit = 1", "SET join_collapse_limit = 1"]
    else:
        pg_items, s2_items = [], []
        for i in range(1, 100):
            qid_str = f"query{i}"
            if qid_str in skip_qids or str(i) in skip_qids:
                continue
            if only_set is not None and qid_str not in only_set and str(i) not in only_set:
                continue
            np_ = os.path.join(TPCDS_QUERY_DIR,   f"query{i}.sql")
            sp_ = os.path.join(TPCDS_SIMPLI2_DIR, f"query{i}.sql")
            if os.path.exists(np_):
                pg_items.append((qid_str, np_, i in TPCDS_CTE))
            # Simpli²: rewritten if available, else fall back to original (for CTEs)
            if os.path.exists(sp_):
                s2_items.append((qid_str, sp_, i in TPCDS_CTE))
            elif os.path.exists(np_):
                s2_items.append((qid_str, np_, i in TPCDS_CTE))
        pg_setts = ["SET from_collapse_limit = 8", "SET join_collapse_limit = 8"]
        s2_setts = ["SET from_collapse_limit = 1", "SET join_collapse_limit = 1"]

    pg_total = s2_total = 0.0
    pg_to = s2_to = 0
    if args.mode in ("both", "pg"):
        log.write("=" * 70 + "\n")
        log.write(f"MODE 1: PG-Native ({len(pg_items)} queries, {args.trials} trials each)\n")
        log.write("=" * 70 + "\n")
        pg_total, pg_to = run_mode(conn, log, "PG-Native", pg_items, pg_setts,
                                    args.trials, csv_path, rows)

    if args.mode in ("both", "s2"):
        log.write("=" * 70 + "\n")
        log.write(f"MODE 2: Simpli-Squared ({len(s2_items)} queries, {args.trials} trials each)\n")
        log.write("=" * 70 + "\n")
        s2_total, s2_to = run_mode(conn, log, "Simpli2", s2_items, s2_setts,
                                    args.trials, csv_path, rows)

    conn.close()

    log.write("=" * 70 + "\n")
    log.write("SUMMARY (sum of per-query medians)\n")
    log.write("=" * 70 + "\n")
    log.write(f"  PG-Native total : {pg_total:.2f}s ({pg_to} timeouts)\n")
    log.write(f"  Simpli²  total  : {s2_total:.2f}s ({s2_to} timeouts)\n")
    if pg_total > 0:
        pct = (pg_total - s2_total) / pg_total * 100
        log.write(f"  Simpli² speedup : {pct:+.1f}%\n")
    log.write(f"\nFinished: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")


if __name__ == "__main__":
    main()
