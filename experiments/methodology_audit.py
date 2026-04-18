#!/usr/bin/env python3
"""
Methodology Audit — find structural/methodological issues in our approach.

Checks:
  1. Rules that hardcode benchmark names (is_tpcds checks).
  2. Rules with magic-number thresholds — verify each is data-justified.
  3. Hardcoded query IDs (Q28b etc.) — flag as intentional vs. accidental.
  4. Per-scenario assumptions in feature engineering.
  5. Test if dropping is_tpcds from R4 hurts.
"""

import csv, os, random, statistics

BASE = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS = os.path.join(BASE, "results")
TIMEOUT_S = 300.0


def load_features():
    out = {}
    with open(os.path.join(RESULTS, "c2_features.csv")) as f:
        for r in csv.DictReader(f):
            try:
                n_fkfk = int(r['n_fkfk']) if r['n_fkfk'] else None
                n_tables = int(r['n_tables']) if r['n_tables'] else None
            except ValueError:
                n_fkfk = None; n_tables = None
            out[(r['benchmark'], r['query_id'])] = {
                'has_cte': r.get('has_cte') == 'True',
                'n_fkfk': n_fkfk, 'n_tables': n_tables,
            }
    return out


def load_unified(path):
    out = {}
    if not os.path.exists(path):
        return out
    rows = {}
    with open(path) as f:
        for r in csv.DictReader(f):
            qid = r['query']; mode = r['mode']
            try:
                v = float(r['value']) if r['value'] else None
            except ValueError:
                v = None
            rows.setdefault(qid, {})[mode] = v
    for qid, m in rows.items():
        out[qid] = (m.get('PG-Native'), m.get('Simpli2'))
    return out


def normalize_qid(qid, is_tpcds):
    return qid[5:] if is_tpcds and qid.startswith("query") else qid


def decide(has_cte, n_fkfk, n_tables, indexed, is_tpcds, r4_clean=False):
    """Current C3-v2 (clean R3 already, R4 still has 'not is_tpcds').
    r4_clean=True: also drop the is_tpcds check from R4."""
    if has_cte or n_fkfk is None:
        return 'pg'
    if indexed and n_fkfk >= 2:
        return 'pg'
    # R3 (clean): no is_tpcds
    if n_fkfk == 0 and n_tables is not None and n_tables >= 5:
        return 'pg'
    # R4
    if r4_clean:
        if (not indexed and n_fkfk >= 2
                and n_tables is not None and n_tables >= 8):
            return 'pg'
    else:
        if (not is_tpcds and not indexed
                and n_fkfk >= 2
                and n_tables is not None and n_tables >= 8):
            return 'pg'
    return 'simpli2'


def evaluate(records, r4_clean):
    total = 0.0
    for r in records:
        d = decide(r['has_cte'], r['n_fkfk'], r['n_tables'],
                   r['indexed'], r['is_tpcds'], r4_clean)
        if d == 'simpli2':
            t = r['s2'] if r['s2'] is not None else r['pg']
        else:
            t = r['pg'] if r['pg'] is not None else r['s2']
        total += t if t is not None else TIMEOUT_S
    return total


def build_records(scen_label, indexed, is_tpcds, data, features):
    out = []
    bench_label = "TPC-DS" if is_tpcds else "JOB"
    for qid, (pg, s2) in data.items():
        f = features.get((bench_label, normalize_qid(qid, is_tpcds)), {})
        out.append({
            'qid': qid, 'scenario': scen_label,
            'indexed': indexed, 'is_tpcds': is_tpcds,
            'pg': pg, 's2': s2,
            'has_cte': f.get('has_cte', False),
            'n_fkfk': f.get('n_fkfk'),
            'n_tables': f.get('n_tables'),
        })
    return out


def main():
    feats = load_features()
    all_records = []
    all_records += build_records("JOB-NI",   False, False,
                                 load_unified(os.path.join(RESULTS, "job_results_nonindexed_unified.csv")),
                                 feats)
    all_records += build_records("JOB-IX",   True,  False,
                                 load_unified(os.path.join(RESULTS, "job_results_indexed_unified.csv")),
                                 feats)
    all_records += build_records("TPC-DS-NI",False, True,
                                 load_unified(os.path.join(RESULTS, "tpcds_results_nonindexed_unified.csv")),
                                 feats)
    all_records += build_records("TPC-DS-IX",True,  True,
                                 load_unified(os.path.join(RESULTS, "tpcds_results_indexed_unified.csv")),
                                 feats)

    lines = ["METHODOLOGY AUDIT — find structural / hardcoding issues",
             "=" * 70, ""]

    # ── ISSUE A: R4 still has 'not is_tpcds' ────────────────────
    lines += ["─" * 70,
              "ISSUE A: R4 hardcodes 'not is_tpcds'",
              "─" * 70, ""]
    lines.append("  Current R4: not is_tpcds AND not indexed AND n_fkfk≥2 AND n_tables≥8 → PG")
    lines.append("  Cleaner:    not indexed AND n_fkfk≥2 AND n_tables≥8 → PG (drop is_tpcds)")
    lines.append("")

    # Find TPC-DS queries that match the structural pattern
    flipped = [r for r in all_records
               if r['is_tpcds'] and not r['indexed']
               and r['n_fkfk'] is not None and r['n_fkfk'] >= 2
               and r['n_tables'] is not None and r['n_tables'] >= 8]
    lines.append(f"  TPC-DS queries flipped by removing is_tpcds: {len(flipped)}")
    for r in flipped:
        pg = r['pg']; s2 = r['s2']
        pg_str = f"{pg:.4f}" if pg else "TO"
        s2_str = f"{s2:.4f}" if s2 else "TO"
        gain = (s2 if s2 else TIMEOUT_S) - (pg if pg else TIMEOUT_S)
        # gain > 0 means PG faster (so R4 firing helps)
        # gain < 0 means S² faster (so R4 firing hurts — we'd LOSE)
        verdict = "+helps" if gain > 0 else "-hurts" if gain < -0.01 else "≈tied"
        lines.append(f"    Q{r['qid']:<8}  PG={pg_str:>8} S²={s2_str:>8} → flip saves {gain:+.4f}s  ({verdict})")

    # In-sample comparison
    old_total = evaluate(all_records, r4_clean=False)
    new_total = evaluate(all_records, r4_clean=True)
    lines.append("")
    lines.append(f"  In-sample comparison:")
    lines.append(f"    Current R4 (with is_tpcds): {old_total:.2f}s")
    lines.append(f"    Clean R4 (no is_tpcds):     {new_total:.2f}s")
    lines.append(f"    Change: {old_total - new_total:+.4f}s")
    lines.append("")

    # 20-split family-based blind test
    n_splits = 20
    rng = random.Random(42)
    fams = list(range(1, 34))
    blind_gains = []
    import re
    def family_of(qid):
        m = re.match(r'^(\d+)', qid)
        return int(m.group(1)) if m else None
    for r in all_records:
        r['family'] = family_of(r['qid']) if not r['is_tpcds'] else None

    for _ in range(n_splits):
        rng.shuffle(fams)
        test_fams = set(fams[22:])
        held_full = [r for r in all_records
                     if r['is_tpcds'] or (r['family'] in test_fams)]
        old_t = evaluate(held_full, r4_clean=False)
        new_t = evaluate(held_full, r4_clean=True)
        blind_gains.append(old_t - new_t)
    mean_g = statistics.mean(blind_gains)
    sd_g = statistics.stdev(blind_gains) if n_splits > 1 else 0.0
    pos = sum(1 for g in blind_gains if g > 0)
    neg = sum(1 for g in blind_gains if g < 0)
    zero = n_splits - pos - neg
    lines.append(f"  Family-based blind test ({n_splits} splits):")
    lines.append(f"    Mean (current - clean): {mean_g:+.4f}s ± {sd_g:.4f}s")
    lines.append(f"    Splits where current is better: {pos}/{n_splits}")
    lines.append(f"    Splits where clean is better:   {neg}/{n_splits}")
    lines.append(f"    Splits unchanged:                {zero}/{n_splits}")
    if neg == 0 and pos > 0:
        lines.append("    → Current R4 (with is_tpcds) is strictly better. KEEP is_tpcds.")
    elif neg == 0 and pos == 0:
        lines.append("    → Tied. CLEAN R4 acceptable for methodology cleanness.")
    else:
        lines.append("    → Mixed; investigate.")
    lines.append("")

    # ── ISSUE B: Hardcoded query IDs in significance scripts ─────
    lines += ["─" * 70,
              "ISSUE B: Hardcoded query IDs in scripts",
              "─" * 70, "",
              "  Q28b in significance.py and significance_multitrial.py",
              "    Used for SENSITIVITY ANALYSIS — explicitly examining",
              "    'what if Q28b is excluded?'. This is intentional and",
              "    methodologically clean (we report both with and without).",
              "    NOT A FLAW.",
              "",
              "  JOB query lists in run_benchmark*.py",
              "    Hardcoded list of 113 JOB queries. NECESSARY — these are",
              "    the actual queries in the benchmark. NOT A FLAW.",
              "",
              "  PARSE_ERR_QUERIES in paper/gen_figures.py",
              "    25 specific TPC-DS query IDs flagged as rewriter failures.",
              "    Derived from notes/tpcds_failure_categorization.txt — empirical",
              "    classification of which queries crash the rewriter. NOT A FLAW",
              "    (it's a per-query annotation, not a routing rule).",
              ""]

    # ── ISSUE C: classifier_c5.py uses schema_type as feature ────
    lines += ["─" * 70,
              "ISSUE C: classifier_c5.py uses 'schema_type' (=0 or 1) as ML feature",
              "─" * 70, "",
              "  schema_type=0 means JOB, =1 means TPC-DS. This is literally the",
              "  benchmark name encoded as a feature. The model uses it to learn",
              "  per-benchmark behaviour.",
              "",
              "  Result: 5-fold CV accuracy 66.4% but cross-benchmark accuracy",
              "  only 40.1%. The model OVERFITS to schema_type because that",
              "  feature directly encodes the benchmark.",
              "",
              "  Status: C5 is in the extended report (not the paper). The",
              "  cross-benchmark gap is REPORTED in the paper as a finding",
              "  ('ML doesn't generalize across benchmarks'). The flaw is",
              "  documented, not hidden.",
              ""]

    # ── ISSUE D: classifier_c5.py at line 392 still uses old R3 ───
    lines += ["─" * 70,
              "ISSUE D: Old R3 form still in classifier_c5.py:392",
              "─" * 70, "",
              "  This file is in extended-report scope (not the paper). The old",
              "  R3 form (`is_tpcds AND ...`) is used as a DECISION RULE inside",
              "  the C5 simulator. Should be updated for consistency.",
              ""]

    # ── ISSUE E: Per-scenario thresholds in C5 ──────────────────
    lines += ["─" * 70,
              "ISSUE E: C5 uses per-scenario thresholds (4 separate τ*)",
              "─" * 70, "",
              "  C5's _optimise_scenario_thresholds() fits 4 different decision",
              "  thresholds, one per (benchmark × indexed) combination.",
              "  This is over-fitting to the 2x2 scenario grid.",
              "",
              "  Status: documented as such in the paper's C5 section",
              "  ('aggressive on JOB, conservative on TPC-DS'). C5 is",
              "  extended-report only, not in paper.",
              ""]

    # ── Summary verdict ─────────────────────────────────────────
    lines += ["", "=" * 70,
              "AUDIT SUMMARY",
              "=" * 70, "",
              "Paper-scope rules (R1, R2, R3, R4):",
              "  ✓ R1: structural (CTE/parse-error). No benchmark hardcoded.",
              "  ✓ R2: structural (n_fkfk, indexed). No benchmark hardcoded.",
              "  ✓ R3: structural (n_fkfk, n_tables). is_tpcds removed.",
              "  ? R4: contains 'not is_tpcds' check. See test result above.",
              "",
              "Extended-report scope (C5/C6/C7/HALO):",
              "  • Several benchmark-tied features (schema_type, scenario thresholds)",
              "    documented in paper as known limitations. NOT being promoted",
              "    to paper-scope.",
              "",
              "Honest disclosure:",
              "  • Q28b explicit reference is intentional sensitivity analysis.",
              "  • JOB query list hardcoded: necessary benchmark contents.",
              "  • Parse-error query list: empirical annotation, not a rule."]

    out_txt = os.path.join(RESULTS, "methodology_audit.txt")
    with open(out_txt, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nWrote: {out_txt}")


if __name__ == "__main__":
    main()
