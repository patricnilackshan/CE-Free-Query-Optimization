#!/usr/bin/env python3
"""
For each TPC-DS query that Simpli² "failed/timed-out" on, determine whether
the failure was:
  - PARSE_ERROR: the rewritten SQL is syntactically invalid (rewriter bug)
  - PLAN_ERROR: SQL parses but EXPLAIN fails (e.g., column resolution)
  - TIMEOUT_LIKELY: EXPLAIN succeeds but estimated cost suggests timeout
  - OK: EXPLAIN succeeds with reasonable cost (mystery — needs investigation)

Output: notes/tpcds_failure_categorization.txt
"""

import csv, os, re, psycopg2

BASE = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
TPCDS_DIR = os.path.join(BASE, "tpcds/output-queries")
NATIVE_DIR = os.path.join(BASE, "tpcds/queries")
OUT = os.path.join(BASE, "notes/tpcds_failure_categorization.txt")


def categorize(conn, sql):
    cur = conn.cursor()
    cur.execute("SET from_collapse_limit = 1")
    cur.execute("SET join_collapse_limit = 1")
    try:
        cur.execute("EXPLAIN " + sql)
        plan = "\n".join(r[0] for r in cur.fetchall())
        # Extract top-level cost
        m = re.search(r'cost=\d+\.\d+\.\.(\d+\.\d+)', plan.split("\n")[0])
        if m:
            top_cost = float(m.group(1))
            return ("OK_OR_TIMEOUT_LIKELY", top_cost, plan.split("\n")[0])
        return ("OK_NO_COST", None, plan.split("\n")[0])
    except psycopg2.errors.SyntaxError as e:
        conn.rollback()
        return ("PARSE_ERROR", None, str(e).split('\n')[0])
    except Exception as e:
        conn.rollback()
        msg = str(e).split('\n')[0]
        return ("PLAN_ERROR", None, msg)


def main():
    # Load failure list from CSV
    failures = []
    with open(os.path.join(BASE, "results/tpcds_results_nonindexed.csv")) as f:
        rdr = csv.DictReader(f)
        for r in rdr:
            if not r['simpli2_s'] and r.get('cte_query', '') != 'True':
                failures.append(int(r['query']))

    conn = psycopg2.connect(dbname="tpcds", user=os.environ.get("PGUSER", "postgres"), password=os.environ.get("PGPASSWORD", "postgres"),
                            host=os.environ.get("PGHOST", "localhost"), port=int(os.environ.get("PGPORT", "5432")))
    conn.autocommit = True

    out = []
    out.append("TPC-DS Simpli² FAILURE CATEGORIZATION")
    out.append("=" * 70)
    out.append("")
    out.append("For each query where Simpli² 'timed out' in the original benchmark,")
    out.append("we categorize the actual failure mode by attempting EXPLAIN on the")
    out.append("rewritten SQL. The benchmark's try/except wrapper conflates parse")
    out.append("errors and execution timeouts as the same 'FAILED/TIMEOUT' outcome.")
    out.append("")
    out.append(f"{'qid':>5}  {'category':<20}  {'detail / top-line cost'}")
    out.append("-" * 70)

    counts = {}
    for qid in failures:
        path = os.path.join(TPCDS_DIR, f"query{qid}.sql")
        if not os.path.exists(path):
            continue
        sql = open(path).read()
        sql = re.sub(r'^--.*\n', '', sql)  # strip ALL comment lines (rewriter adds 2)
        # Some queries have multiple statement; take everything up to last semicolon
        category, cost, detail = categorize(conn, sql)
        counts[category] = counts.get(category, 0) + 1
        cost_str = f"cost={cost:.0f}" if cost is not None else ""
        out.append(f"  Q{qid:>2}  {category:<20}  {cost_str}  {detail[:50]}")

    out.append("")
    out.append("Summary:")
    for cat, n in sorted(counts.items(), key=lambda x: -x[1]):
        out.append(f"  {cat:<22} {n:>3}")
    out.append(f"  {'TOTAL':<22} {sum(counts.values()):>3}")

    out.append("")
    out.append("Implications:")
    out.append("  PARSE_ERROR queries are NOT execution timeouts — they are SQL")
    out.append("  rewriter limitations (failure to handle subqueries / window")
    out.append("  functions). These should be reported separately from the actual")
    out.append("  performance regression on star-schema queries.")
    out.append("")
    out.append("  PLAN_ERROR queries also reflect rewriter issues (column scoping,")
    out.append("  reserved-word handling, etc.) rather than slow plans.")
    out.append("")
    out.append("  Only OK_OR_TIMEOUT_LIKELY queries can be attributed to the")
    out.append("  algorithmic star-topology mismatch we discuss in Section 5.")

    conn.close()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        f.write("\n".join(out) + "\n")
    print(f"Wrote: {OUT}")
    print("\n".join(out[-15:]))


if __name__ == "__main__":
    main()
