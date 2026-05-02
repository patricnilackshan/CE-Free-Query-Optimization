#!/usr/bin/env python3
"""
Smoke tests — run after `make test` to catch regressions in analysis scripts
without touching the database.

Each test prints PASS/FAIL and a short message. Exits non-zero if any fail.
"""

import csv, os, sys

BASE = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS = os.path.join(BASE, "results")

# ── Test infrastructure ─────────────────────────────────────────
PASS, FAIL = 0, 0
def check(name, cond, msg=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}: {msg}")


def csv_rows(path):
    if not os.path.exists(path): return []
    with open(path) as f:
        return list(csv.DictReader(f))


# ── Tests ───────────────────────────────────────────────────────
def test_required_files():
    print("\n[1/5] Required artefacts present:")
    for rel in [
        "results/c2_features.csv",
        "results/c3_simulation.csv",
        "results/significance.txt",
        "results/penalty_sensitivity.csv",
        "results/c3_holdout.txt",
        "results/c3_routing_breakdown.csv",
        "results/multitrial_summary.txt",
        "results/SUMMARY.md",
        "notes/timeout_plans.txt",
        "notes/tpcds_failure_categorization.txt",
        "paper/main.tex",
        "paper/refs.bib",
        "Dockerfile",
        "Makefile",
        "requirements.txt",
    ]:
        path = os.path.join(BASE, rel)
        check(rel, os.path.exists(path), f"missing: {path}")


def test_features_shape():
    print("\n[2/5] c2_features.csv has expected shape:")
    rows = csv_rows(os.path.join(RESULTS, "c2_features.csv"))
    check("c2_features has 212 rows", len(rows) == 212,
          f"got {len(rows)}")
    job_rows = [r for r in rows if r['benchmark'] == 'JOB']
    tds_rows = [r for r in rows if r['benchmark'] == 'TPC-DS']
    check("113 JOB rows", len(job_rows) == 113, f"got {len(job_rows)}")
    check("99 TPC-DS rows", len(tds_rows) == 99, f"got {len(tds_rows)}")
    check("has_cte column populated", all('has_cte' in r for r in rows))


def test_c3_routing_invariants():
    print("\n[3/5] C3 routing breakdown invariants:")
    rows = csv_rows(os.path.join(RESULTS, "c3_routing_breakdown.csv"))
    # 113×2 JOB + 99×2 TPC-DS = 424 query/scenario pairs
    check("c3_routing has 424 rows", len(rows) == 424,
          f"got {len(rows)}")
    rules = {r['rule'] for r in rows}
    check("rules are R1/R2/R3/default", rules <= {'R1','R2','R3','default'},
          f"got {rules}")
    # R1 must fire for every CTE query (28 TPC-DS CTEs × 2 scenarios = 56,
    # plus parse-failure queries)
    cte_rows = [r for r in rows if r['has_cte'] == 'True']
    cte_to_pg = [r for r in cte_rows if r['rule'] == 'R1']
    check("all CTE queries route via R1",
          len(cte_to_pg) == len(cte_rows),
          f"only {len(cte_to_pg)}/{len(cte_rows)}")


def test_significance_invariants():
    print("\n[4/5] Significance report invariants:")
    path = os.path.join(RESULTS, "significance.txt")
    if not os.path.exists(path):
        check("significance.txt exists", False, "missing")
        return
    txt = open(path).read()
    check("significance has 4 SCENARIO sections",
          txt.count("SCENARIO:") == 4)
    check("Holm-corrected p-values reported",
          "Holm-adj p" in txt)
    check("geometric mean reported",
          "Geometric mean" in txt)
    check("Q28b sensitivity present",
          "Q28b SENSITIVITY" in txt)


def test_holdout_invariants():
    print("\n[5/5] Held-out C3 evaluation invariants:")
    path = os.path.join(RESULTS, "c3_holdout.txt")
    if not os.path.exists(path):
        check("c3_holdout.txt exists", False, "missing")
        return
    txt = open(path).read()
    check("Protocol A reported", "PROTOCOL A" in txt)
    check("Protocol B reported", "PROTOCOL B" in txt)
    check("Generalisation gap reported",
          "Generalisation gap" in txt)


def main():
    print("Running smoke tests...")
    test_required_files()
    test_features_shape()
    test_c3_routing_invariants()
    test_significance_invariants()
    test_holdout_invariants()
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(0 if FAIL == 0 else 1)


if __name__ == "__main__":
    main()
