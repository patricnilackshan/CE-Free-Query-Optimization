"""
C2 — Failure Condition Analysis
================================
Extracts per-query structural features from JOB and TPC-DS queries:
  - n_tables       : tables in FROM clause
  - n_joins        : total join predicates detected
  - n_fkpk         : FK→PK joins (1-to-many: one side is a PK column)
  - n_fkfk         : FK→FK joins (many-to-many: neither side is PK)
  - fkfk_frac      : n_fkfk / n_joins  (fraction of many-to-many joins)
  - density        : n_joins / n_tables  (join graph connectivity)

Then correlates with Simpli² speedup/failure across all 4 scenarios to
answer: "When does Simpli² fail, and why?"

Outputs:
  results/c2_features.csv   — per-query feature table with all speedups
  results/c2_analysis.txt   — printed summary of failure patterns

Usage:
  conda run -n db-internals python experiments/analyze_c2.py
"""

import os, re, csv, psycopg2
from collections import defaultdict

BASE        = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
JOB_DIR     = os.path.join(BASE, "Simpli-Squared/join-order-benchmark")
TPCDS_DIR   = os.path.join(BASE, "tpcds/queries")
RESULTS_DIR = os.path.join(BASE, "results")
OUT_CSV     = os.path.join(RESULTS_DIR, "c2_features.csv")
OUT_TXT     = os.path.join(RESULTS_DIR, "c2_analysis.txt")

DB_IMDB  = {"dbname":"imdb",  "user":os.environ.get("PGUSER", "postgres"),"password":os.environ.get("PGPASSWORD", "postgres"),"host":os.environ.get("PGHOST", "localhost"),"port":int(os.environ.get("PGPORT", "5432"))}
DB_TPCDS = {"dbname":"tpcds", "user":os.environ.get("PGUSER", "postgres"),"password":os.environ.get("PGPASSWORD", "postgres"),"host":os.environ.get("PGHOST", "localhost"),"port":int(os.environ.get("PGPORT", "5432"))}


# ── Load database metadata ────────────────────────────────────────────────────

def load_pks(db_config):
    """Returns {table_name: set(pk_columns)}."""
    conn = psycopg2.connect(**db_config)
    cur = conn.cursor()
    cur.execute("""
        SELECT kcu.table_name, kcu.column_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON tc.constraint_name = kcu.constraint_name
        WHERE tc.constraint_type = 'PRIMARY KEY' AND tc.table_schema = 'public'
    """)
    pks = {}
    for tbl, col in cur.fetchall():
        pks.setdefault(tbl, set()).add(col)
    conn.close()
    return pks

def load_col_to_tables(db_config, col_suffix):
    """Returns {col_name: [table_names]} for columns matching suffix."""
    conn = psycopg2.connect(**db_config)
    cur = conn.cursor()
    cur.execute("""
        SELECT table_name, column_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND column_name LIKE %s
        ORDER BY table_name, column_name
    """, (f'%{col_suffix}',))
    col_map = {}
    for tbl, col in cur.fetchall():
        col_map.setdefault(col, []).append(tbl)
    conn.close()
    return col_map

print("Loading database metadata...")
IMDB_PKS   = load_pks(DB_IMDB)   # all 'id'
TPCDS_PKS  = load_pks(DB_TPCDS)  # _sk PKs
TPCDS_COLS = load_col_to_tables(DB_TPCDS, '_sk')
print(f"  IMDB: {len(IMDB_PKS)} tables with PKs")
print(f"  TPC-DS: {len(TPCDS_PKS)} tables with PKs, {len(TPCDS_COLS)} _sk columns")


# ── SQL parsing helpers ───────────────────────────────────────────────────────

def parse_from(from_str):
    """Returns alias->real_table dict."""
    as_map = {}
    for entry in re.split(r',', from_str):
        entry = entry.strip()
        if not entry:
            continue
        parts = entry.split()
        if len(parts) == 1:
            tbl = alias = parts[0]
        elif len(parts) == 2:
            tbl, alias = parts[0], parts[1]
        elif len(parts) == 3 and parts[1].upper() == 'AS':
            tbl, alias = parts[0], parts[2]
        else:
            tbl, alias = parts[0], parts[-1]
        as_map[alias] = tbl
    return as_map


def extract_join_features_job(sql, pk_cols):
    """
    Parse a JOB query (qualified col refs: alias.col = alias.col).
    Returns (n_tables, n_joins, n_fkpk, n_fkfk).
    """
    sql_flat = re.sub(r'\s+', ' ', sql)
    where_m = re.search(r'\bFROM\b(.+?)\bWHERE\b(.+)$', sql_flat, re.IGNORECASE | re.DOTALL)
    if not where_m:
        return None

    from_str   = where_m.group(1).strip()
    where_str  = where_m.group(2).strip()
    as_map     = parse_from(from_str)
    n_tables   = len(as_map)

    raw_parts = re.split(r'\bAND\b', where_str, flags=re.IGNORECASE)
    n_fkpk = n_fkfk = 0

    for p in raw_parts:
        p = p.strip().strip('()')
        if '=' not in p or '<' in p or '>' in p:
            continue
        sides = p.split('=', 1)
        left  = sides[0].strip().lstrip('(')
        right = sides[1].strip().rstrip(')')

        if "'" in left or "'" in right:
            continue
        try:
            float(right); continue
        except ValueError:
            pass

        if '.' not in left or '.' not in right:
            continue

        la, lc = left.split('.')[0].strip(), left.split('.')[1].strip()
        ra, rc = right.split('.')[0].strip(), right.split('.')[1].strip()

        if la not in as_map or ra not in as_map:
            continue
        if la == ra:
            continue

        lt = as_map[la]
        rt = as_map[ra]
        lpk = lc in pk_cols.get(lt, set())
        rpk = rc in pk_cols.get(rt, set())

        if lpk or rpk:
            n_fkpk += 1
        else:
            n_fkfk += 1

    n_joins = n_fkpk + n_fkfk
    return n_tables, n_joins, n_fkpk, n_fkfk


def extract_join_features_tpcds(sql, pk_cols, col_to_tables):
    """
    Parse a TPC-DS query (unqualified _sk col refs: col = col).
    Returns (n_tables, n_joins, n_fkpk, n_fkfk) or None.
    """
    if re.search(r'^\s*WITH\b', sql, re.IGNORECASE | re.MULTILINE):
        return None  # CTE — skip structural analysis

    sql_flat = re.sub(r'\s+', ' ', sql)
    where_m = re.search(r'\bFROM\b(.+?)\bWHERE\b(.+)$', sql_flat, re.IGNORECASE | re.DOTALL)
    if not where_m:
        return None

    from_str  = where_m.group(1).strip()
    where_str = where_m.group(2).strip()
    as_map    = parse_from(from_str)
    n_tables  = len(as_map)

    real_to_alias = {v: k for k, v in as_map.items()}
    raw_parts = re.split(r'\bAND\b', where_str, flags=re.IGNORECASE)
    n_fkpk = n_fkfk = 0

    for p in raw_parts:
        p = p.strip().rstrip(')')
        if '=' not in p or '<' in p or '>' in p:
            continue
        sides = p.split('=', 1)
        left  = sides[0].strip().lstrip('(')
        right = sides[1].strip().rstrip(')')

        if "'" in left or "'" in right:
            continue
        try:
            float(right); continue
        except ValueError:
            pass

        # Resolve left side
        if '.' in left:
            la = left.split('.')[0].strip()
            lc = left.split('.')[1].strip()
            if la not in as_map:
                continue
        else:
            lc = left.strip()
            if '_sk' not in lc:
                continue
            cands = [t for t in col_to_tables.get(lc, []) if t in as_map.values()]
            if len(cands) != 1:
                continue
            la = real_to_alias.get(cands[0], cands[0])

        # Resolve right side
        if '.' in right:
            ra = right.split('.')[0].strip()
            rc = right.split('.')[1].strip()
            if ra not in as_map:
                continue
        else:
            rc = right.strip()
            if '_sk' not in rc:
                continue
            cands = [t for t in col_to_tables.get(rc, []) if t in as_map.values()]
            if len(cands) != 1:
                continue
            ra = real_to_alias.get(cands[0], cands[0])

        if la == ra:
            continue
        if '_sk' not in lc and '_sk' not in rc:
            continue

        lt = as_map.get(la, la)
        rt = as_map.get(ra, ra)
        lpk = lc in pk_cols.get(lt, set())
        rpk = rc in pk_cols.get(rt, set())

        if lpk or rpk:
            n_fkpk += 1
        else:
            n_fkfk += 1

    n_joins = n_fkpk + n_fkfk
    if n_joins == 0:
        return None
    return n_tables, n_joins, n_fkpk, n_fkfk


# ── Load benchmark results ────────────────────────────────────────────────────

def load_csv(path):
    rows = {}
    if not os.path.exists(path):
        return rows
    with open(path) as f:
        for r in csv.DictReader(f):
            rows[r['query']] = r
    return rows

print("Loading benchmark results...")
job_ni  = load_csv(os.path.join(RESULTS_DIR, "job_results_nonindexed.csv"))
job_ix  = load_csv(os.path.join(RESULTS_DIR, "job_results_indexed.csv"))
tds_ni  = load_csv(os.path.join(RESULTS_DIR, "tpcds_results_nonindexed.csv"))
tds_ix  = load_csv(os.path.join(RESULTS_DIR, "tpcds_results_indexed.csv"))
print(f"  JOB NI: {len(job_ni)}  JOB IX: {len(job_ix)}  TDS NI: {len(tds_ni)}  TDS IX: {len(tds_ix)}")


# ── Extract features from all queries ────────────────────────────────────────

records = []

# --- JOB ---
print("\nExtracting JOB query features...")
job_files = sorted(f for f in os.listdir(JOB_DIR) if f.endswith('.sql'))
for fname in job_files:
    qid = fname.replace('.sql', '')
    sql = open(os.path.join(JOB_DIR, fname)).read()
    feats = extract_join_features_job(sql, IMDB_PKS)
    if feats is None:
        continue
    n_tables, n_joins, n_fkpk, n_fkfk = feats

    def speedup(row):
        if not row:
            return None
        pg = row.get('pg_native_s') or row.get('pg_time_s')
        s2 = row.get('simpli2_s')
        if pg and s2:
            return round(float(pg) / float(s2), 4)
        return None

    def s2_timeout(row):
        if not row:
            return None
        s2 = row.get('simpli2_s')
        pg = row.get('pg_native_s') or row.get('pg_time_s')
        return bool(pg and not s2)

    r_ni = job_ni.get(qid, {})
    r_ix = job_ix.get(qid, {})

    records.append({
        'benchmark':  'JOB',
        'query_id':   qid,
        'has_cte':    False,
        'n_tables':   n_tables,
        'n_joins':    n_joins,
        'n_fkpk':     n_fkpk,
        'n_fkfk':     n_fkfk,
        'fkfk_frac':  round(n_fkfk / n_joins, 3) if n_joins else 0,
        'density':    round(n_joins / n_tables, 3) if n_tables else 0,
        'speedup_ni': speedup(r_ni),
        'speedup_ix': speedup(r_ix),
        's2_timeout_ni': s2_timeout(r_ni),
        's2_timeout_ix': s2_timeout(r_ix),
    })

print(f"  {len(records)} JOB queries parsed")

# --- TPC-DS ---
print("Extracting TPC-DS query features...")
CTE_QUERIES = {1,2,4,5,11,14,23,24,30,31,33,39,47,54,56,57,58,59,60,64,74,77,78,80,81,83,95,97}
tpcds_files = sorted(f for f in os.listdir(TPCDS_DIR) if f.endswith('.sql'))
tds_parsed = 0

for fname in tpcds_files:
    m = re.match(r'query(\d+)\.sql', fname)
    if not m:
        continue
    qnum = int(m.group(1))
    qid  = str(qnum)
    sql  = open(os.path.join(TPCDS_DIR, fname)).read()
    has_cte = qnum in CTE_QUERIES

    feats = extract_join_features_tpcds(sql, TPCDS_PKS, TPCDS_COLS)

    r_ni = tds_ni.get(qid, {})
    r_ix = tds_ix.get(qid, {})

    def speedup(row):
        if not row:
            return None
        pg = row.get('pg_native_s')
        s2 = row.get('simpli2_s')
        if pg and s2:
            return round(float(pg) / float(s2), 4)
        return None

    def s2_timeout(row):
        if not row:
            return None
        pg = row.get('pg_native_s')
        s2 = row.get('simpli2_s')
        return bool(pg and not s2)

    if feats is None:
        # CTE or no join preds — record with null features
        records.append({
            'benchmark':  'TPC-DS',
            'query_id':   qid,
            'has_cte':    has_cte,
            'n_tables':   None,
            'n_joins':    None,
            'n_fkpk':     None,
            'n_fkfk':     None,
            'fkfk_frac':  None,
            'density':    None,
            'speedup_ni': speedup(r_ni),
            'speedup_ix': speedup(r_ix),
            's2_timeout_ni': s2_timeout(r_ni),
            's2_timeout_ix': s2_timeout(r_ix),
        })
    else:
        n_tables, n_joins, n_fkpk, n_fkfk = feats
        records.append({
            'benchmark':  'TPC-DS',
            'query_id':   qid,
            'has_cte':    has_cte,
            'n_tables':   n_tables,
            'n_joins':    n_joins,
            'n_fkpk':     n_fkpk,
            'n_fkfk':     n_fkfk,
            'fkfk_frac':  round(n_fkfk / n_joins, 3) if n_joins else 0,
            'density':    round(n_joins / n_tables, 3) if n_tables else 0,
            'speedup_ni': speedup(r_ni),
            'speedup_ix': speedup(r_ix),
            's2_timeout_ni': s2_timeout(r_ni),
            's2_timeout_ix': s2_timeout(r_ix),
        })
        tds_parsed += 1

print(f"  {tds_parsed} TPC-DS queries parsed (structural features)")
print(f"  Total records: {len(records)}")


# ── Save feature CSV ──────────────────────────────────────────────────────────

fields = ['benchmark','query_id','has_cte','n_tables','n_joins','n_fkpk','n_fkfk',
          'fkfk_frac','density','speedup_ni','speedup_ix','s2_timeout_ni','s2_timeout_ix']

with open(OUT_CSV, 'w', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=fields)
    writer.writeheader()
    writer.writerows(records)
print(f"\nFeatures saved to: {OUT_CSV}")


# ── Analysis ──────────────────────────────────────────────────────────────────

lines = []
def p(s=''):
    print(s)
    lines.append(s)

p("=" * 70)
p("C2 FAILURE CONDITION ANALYSIS — Simpli-Squared")
p("=" * 70)


def analyse_group(group, scenario_label):
    """Given a list of records with a speedup value, print stats."""
    valid   = [r['_sp'] for r in group if r['_sp'] is not None]
    wins    = [s for s in valid if s > 1.0]
    losses  = [s for s in valid if s <= 1.0]
    timeouts = sum(1 for r in group if r.get('_to'))
    if not valid:
        p(f"  {scenario_label}: no valid data")
        return
    avg_sp  = sum(valid) / len(valid)
    win_pct = len(wins) / len(valid) * 100
    p(f"  {scenario_label}:")
    p(f"    n={len(group)}  valid={len(valid)}  timeouts={timeouts}")
    p(f"    avg speedup={avg_sp:.3f}x  win_rate={win_pct:.0f}%")
    if valid:
        p(f"    best={max(valid):.2f}x  worst={min(valid):.2f}x")


# ── 1. Overall by benchmark × scenario ───────────────────────────────────────
p()
p("── 1. Overall Results by Benchmark × Scenario ──────────────────────────")
for bench in ['JOB', 'TPC-DS']:
    p(f"\n{bench}:")
    for scenario, sp_key, to_key in [
        ('Non-indexed', 'speedup_ni', 's2_timeout_ni'),
        ('Indexed',     'speedup_ix', 's2_timeout_ix'),
    ]:
        grp = [dict(r, _sp=r[sp_key], _to=r[to_key])
               for r in records if r['benchmark'] == bench]
        analyse_group(grp, scenario)


# ── 2. JOB: breakdown by n_fkfk ──────────────────────────────────────────────
p()
p("── 2. JOB: Breakdown by FK-FK Join Count ────────────────────────────────")
job_recs = [r for r in records if r['benchmark'] == 'JOB' and r['n_fkfk'] is not None]
for scenario, sp_key, to_key in [
    ('Non-indexed', 'speedup_ni', 's2_timeout_ni'),
    ('Indexed',     'speedup_ix', 's2_timeout_ix'),
]:
    p(f"\n  {scenario}:")
    p(f"  {'n_fkfk':<8} {'n_queries':<10} {'avg_speedup':<14} {'win_rate':<12} {'timeouts'}")
    p(f"  {'-'*56}")
    max_fkfk = max(r['n_fkfk'] for r in job_recs)
    for bucket in range(0, min(max_fkfk + 1, 6)):
        grp = [r for r in job_recs if r['n_fkfk'] == bucket]
        if not grp:
            continue
        valid = [r[sp_key] for r in grp if r[sp_key] is not None]
        tos   = sum(1 for r in grp if r[to_key])
        if valid:
            avg = sum(valid) / len(valid)
            win = sum(1 for s in valid if s > 1.0) / len(valid) * 100
            p(f"  {bucket:<8} {len(grp):<10} {avg:<14.3f} {win:<11.0f}% {tos}")
        else:
            p(f"  {bucket:<8} {len(grp):<10} {'N/A':<14} {'N/A':<12} {tos}")


# ── 3. JOB: breakdown by n_tables ─────────────────────────────────────────────
p()
p("── 3. JOB: Breakdown by Table Count ────────────────────────────────────")
p("\n  Non-indexed:")
p(f"  {'n_tables':<10} {'n_queries':<10} {'avg_speedup':<14} {'win_rate':<12} {'timeouts'}")
p(f"  {'-'*56}")
for t_count in sorted(set(r['n_tables'] for r in job_recs)):
    grp   = [r for r in job_recs if r['n_tables'] == t_count]
    valid = [r['speedup_ni'] for r in grp if r['speedup_ni'] is not None]
    tos   = sum(1 for r in grp if r['s2_timeout_ni'])
    if valid:
        avg = sum(valid) / len(valid)
        win = sum(1 for s in valid if s > 1.0) / len(valid) * 100
        p(f"  {t_count:<10} {len(grp):<10} {avg:<14.3f} {win:<11.0f}% {tos}")


# ── 4. TPC-DS: breakdown by n_fkfk ───────────────────────────────────────────
p()
p("── 4. TPC-DS: Breakdown by FK-FK Join Count (non-CTE only) ─────────────")
tds_noncte = [r for r in records
              if r['benchmark'] == 'TPC-DS' and not r['has_cte'] and r['n_fkfk'] is not None]
for scenario, sp_key, to_key in [
    ('Non-indexed', 'speedup_ni', 's2_timeout_ni'),
    ('Indexed',     'speedup_ix', 's2_timeout_ix'),
]:
    p(f"\n  {scenario}:")
    p(f"  {'n_fkfk':<8} {'n_queries':<10} {'avg_speedup':<14} {'win_rate':<12} {'timeouts'}")
    p(f"  {'-'*56}")
    max_fkfk = max((r['n_fkfk'] for r in tds_noncte), default=0)
    for bucket in range(0, min(max_fkfk + 1, 6)):
        grp   = [r for r in tds_noncte if r['n_fkfk'] == bucket]
        if not grp:
            continue
        valid = [r[sp_key] for r in grp if r[sp_key] is not None]
        tos   = sum(1 for r in grp if r[to_key])
        if valid:
            avg = sum(valid) / len(valid)
            win = sum(1 for s in valid if s > 1.0) / len(valid) * 100
            p(f"  {bucket:<8} {len(grp):<10} {avg:<14.3f} {win:<11.0f}% {tos}")
        else:
            p(f"  {bucket:<8} {len(grp):<10} {'N/A':<14} {'N/A':<12} {tos}")


# ── 5. Catastrophic failures (>10x worse or timeout) ─────────────────────────
p()
p("── 5. Catastrophic Failures — Simpli² 10× Worse or Timeout ─────────────")
for bench, sp_key, to_key, scenario in [
    ('JOB',    'speedup_ni', 's2_timeout_ni', 'JOB Non-indexed'),
    ('JOB',    'speedup_ix', 's2_timeout_ix', 'JOB Indexed'),
    ('TPC-DS', 'speedup_ni', 's2_timeout_ni', 'TPC-DS Non-indexed'),
    ('TPC-DS', 'speedup_ix', 's2_timeout_ix', 'TPC-DS Indexed'),
]:
    fails = [r for r in records
             if r['benchmark'] == bench
             and (r[to_key] or (r[sp_key] is not None and r[sp_key] < 0.1))]
    if fails:
        p(f"\n  {scenario} ({len(fails)} failures):")
        for r in sorted(fails, key=lambda x: x[sp_key] or 0)[:8]:
            n_fkfk = r['n_fkfk']
            sp     = r[sp_key]
            label  = 'TIMEOUT' if r[to_key] else f'{sp:.3f}x'
            p(f"    Q{r['query_id']:<6} n_tables={r['n_tables']}  n_fkfk={n_fkfk}  speedup={label}")


# ── 6. Best wins ──────────────────────────────────────────────────────────────
p()
p("── 6. Best Simpli² Wins (top 5 per scenario) ────────────────────────────")
for bench, sp_key, scenario in [
    ('JOB',    'speedup_ni', 'JOB Non-indexed'),
    ('JOB',    'speedup_ix', 'JOB Indexed'),
    ('TPC-DS', 'speedup_ni', 'TPC-DS Non-indexed'),
]:
    wins = [r for r in records if r['benchmark'] == bench and r[sp_key] and r[sp_key] > 1.0]
    wins.sort(key=lambda x: -x[sp_key])
    p(f"\n  {scenario}:")
    for r in wins[:5]:
        p(f"    Q{r['query_id']:<6} n_tables={r['n_tables']}  n_fkfk={r['n_fkfk']}  speedup={r[sp_key]:.2f}x")


# ── 7. Key thresholds ─────────────────────────────────────────────────────────
p()
p("── 7. Key Pattern Summary ───────────────────────────────────────────────")
p()

# JOB: FK-FK = 0 vs > 0, non-indexed
job_ni_fkfk0 = [r['speedup_ni'] for r in job_recs if r['n_fkfk'] == 0 and r['speedup_ni']]
job_ni_fkfk1 = [r['speedup_ni'] for r in job_recs if r['n_fkfk'] >= 1 and r['speedup_ni']]
job_ix_fkfk0 = [r['speedup_ix'] for r in job_recs if r['n_fkfk'] == 0 and r['speedup_ix']]
job_ix_fkfk1 = [r['speedup_ix'] for r in job_recs if r['n_fkfk'] >= 1 and r['speedup_ix']]

def avg(lst): return sum(lst)/len(lst) if lst else float('nan')
def winr(lst): return sum(1 for x in lst if x>1)/len(lst)*100 if lst else float('nan')

p("  JOB — does FK-FK count predict outcome?")
p(f"    Non-indexed, n_fkfk=0 : avg={avg(job_ni_fkfk0):.2f}x  win%={winr(job_ni_fkfk0):.0f}%  (n={len(job_ni_fkfk0)})")
p(f"    Non-indexed, n_fkfk≥1 : avg={avg(job_ni_fkfk1):.2f}x  win%={winr(job_ni_fkfk1):.0f}%  (n={len(job_ni_fkfk1)})")
p(f"    Indexed,     n_fkfk=0 : avg={avg(job_ix_fkfk0):.2f}x  win%={winr(job_ix_fkfk0):.0f}%  (n={len(job_ix_fkfk0)})")
p(f"    Indexed,     n_fkfk≥1 : avg={avg(job_ix_fkfk1):.2f}x  win%={winr(job_ix_fkfk1):.0f}%  (n={len(job_ix_fkfk1)})")

p()
tds_ni_fkfk0 = [r['speedup_ni'] for r in tds_noncte if r['n_fkfk'] == 0 and r['speedup_ni']]
tds_ni_fkfk1 = [r['speedup_ni'] for r in tds_noncte if r['n_fkfk'] >= 1 and r['speedup_ni']]
tds_ix_fkfk0 = [r['speedup_ix'] for r in tds_noncte if r['n_fkfk'] == 0 and r['speedup_ix']]
tds_ix_fkfk1 = [r['speedup_ix'] for r in tds_noncte if r['n_fkfk'] >= 1 and r['speedup_ix']]
tds_ni_t0 = sum(1 for r in tds_noncte if r['n_fkfk'] == 0 and r['s2_timeout_ni'])
tds_ni_t1 = sum(1 for r in tds_noncte if r['n_fkfk'] >= 1 and r['s2_timeout_ni'])

p("  TPC-DS (non-CTE) — does FK-FK count predict outcome?")
p(f"    Non-indexed, n_fkfk=0 : avg={avg(tds_ni_fkfk0):.2f}x  win%={winr(tds_ni_fkfk0):.0f}%  timeouts={tds_ni_t0}  (n={len(tds_noncte)-sum(1 for r in tds_noncte if r['n_fkfk']>=1)})")
p(f"    Non-indexed, n_fkfk≥1 : avg={avg(tds_ni_fkfk1):.2f}x  win%={winr(tds_ni_fkfk1):.0f}%  timeouts={tds_ni_t1}  (n={sum(1 for r in tds_noncte if r['n_fkfk']>=1)})")
p(f"    Indexed,     n_fkfk=0 : avg={avg(tds_ix_fkfk0):.2f}x  win%={winr(tds_ix_fkfk0):.0f}%  (n={len(tds_ix_fkfk0)})")
p(f"    Indexed,     n_fkfk≥1 : avg={avg(tds_ix_fkfk1):.2f}x  win%={winr(tds_ix_fkfk1):.0f}%  (n={len(tds_ix_fkfk1)})")

p()
p("  Safe to use Simpli² (heuristic rules):")
p("    ✓ JOB, non-indexed, n_fkfk=0       → consistently fast")
p("    ✓ JOB, non-indexed, n_fkfk=1       → usually fine")
p("    ✗ JOB, indexed, any                → high risk (index NL joins blocked)")
p("    ✗ TPC-DS, n_fkfk≥1 (star schema)  → risk of cross-product plans")
p("    ✗ TPC-DS, any, indexed             → similar risk to non-indexed (no phase transition)")

p()
p("=" * 70)

# ── Save text output ──────────────────────────────────────────────────────────
with open(OUT_TXT, 'w') as f:
    f.write('\n'.join(lines))
print(f"Analysis saved to: {OUT_TXT}")
