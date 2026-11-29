"""
Simpli-Squared adapter for TPC-DS.
Reads TPC-DS queries, applies the Simpli² join ordering algorithm,
and writes rewritten SQL to tpcds/output-queries/.

Key differences from JOB adapter:
- TPC-DS join predicates use UNQUALIFIED column names (no table.col prefix)
- Resolves columns to tables via schema column lookup
- FK/PK detection uses database primary key constraints (not 'id' heuristic)
- CTE queries are skipped (copied as-is)
"""

import os, re, psycopg2
from operator import itemgetter
from collections import OrderedDict

DB = {"dbname": "tpcds", "user": os.environ.get("PGUSER", "postgres"), "host": os.environ.get("PGHOST", "localhost"),
      "port": int(os.environ.get("PGPORT", "5432")), "password": os.environ.get("PGPASSWORD", "postgres")}

QUERY_DIR  = "/home/ubuntu/DB Project/tpcds/queries"
OUTPUT_DIR = "/home/ubuntu/DB Project/tpcds/output-queries"
os.makedirs(OUTPUT_DIR, exist_ok=True)

conn = psycopg2.connect(**DB)
conn.autocommit = True
cur = conn.cursor()

# ── Load table sizes ─────────────────────────────────────────────────────────
print("Loading table sizes...")
cur.execute("SELECT relname, n_live_tup FROM pg_stat_user_tables ORDER BY relname")
TT_dict = {r[0]: r[1] for r in cur.fetchall()}
for tbl, cnt in list(TT_dict.items()):
    if cnt == 0:
        cur.execute(f"SELECT COUNT(*) FROM {tbl}")
        TT_dict[tbl] = cur.fetchone()[0]

# ── Load primary key columns ─────────────────────────────────────────────────
print("Loading primary keys...")
cur.execute("""
    SELECT kcu.table_name, kcu.column_name
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage kcu
      ON tc.constraint_name = kcu.constraint_name
    WHERE tc.constraint_type = 'PRIMARY KEY' AND tc.table_schema = 'public'
""")
PK_COLS = {}  # table_name -> set of pk columns
for tbl, col in cur.fetchall():
    PK_COLS.setdefault(tbl, set()).add(col)

# ── Load all _sk columns: column_name -> list of table_names ─────────────────
print("Loading _sk column mapping...")
cur.execute("""
    SELECT table_name, column_name
    FROM information_schema.columns
    WHERE table_schema = 'public' AND column_name LIKE '%_sk'
    ORDER BY table_name, column_name
""")
COL_TO_TABLES = {}  # col_name -> [table_name, ...]
for tbl, col in cur.fetchall():
    COL_TO_TABLES.setdefault(col, []).append(tbl)

conn.close()
print(f"  {len(TT_dict)} tables, {len(PK_COLS)} with PKs, {len(COL_TO_TABLES)} _sk columns\n")


# ── Simpli² helpers ───────────────────────────────────────────────────────────

def tt_sort(tbls, as_mapping, reverse):
    sizes = {t: TT_dict.get(as_mapping.get(t, t), 0) for t in tbls}
    return list(OrderedDict(sorted(sizes.items(), key=itemgetter(1),
                                   reverse=reverse)).keys())


def tt_sort_g(tbls, as_mapping, reverse, fk_jg):
    sizes = {t: TT_dict.get(as_mapping.get(t, t), 0) for t in tbls}
    sorted_tbls = list(OrderedDict(sorted(sizes.items(), key=itemgetter(1),
                                          reverse=reverse)).keys())
    final, joined, remaining = [], [], list(sorted_tbls)
    joined.append(remaining[0]); final.append(remaining[0]); remaining.pop(0)
    i = 0
    while remaining:
        cand = remaining[i]
        connected = False
        for tbl in joined:
            if cand in fk_jg.get(tbl, []):
                joined.append(cand); final.append(cand)
                remaining.remove(cand); i = 0; connected = True; break
        if not connected:
            i += 1
    return final


def update_jg(tbl, fk_jg):
    for k in fk_jg:
        if tbl in fk_jg[k]:
            fk_jg[k].remove(tbl)
    return fk_jg


def is_pk(col, real_tbl):
    return col in PK_COLS.get(real_tbl, set())


# ── FROM clause parser ────────────────────────────────────────────────────────

def parse_from(from_str):
    """Returns (alias->real_table dict, [(alias, real_tbl, original_text)])"""
    as_map, order = {}, []
    for entry in from_str.split(','):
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
        order.append((alias, tbl, entry))
    return as_map, order


# ── Join predicate extractor ──────────────────────────────────────────────────

def extract_join_predicates(where_clause, as_map):
    """
    Find join predicates in TPC-DS WHERE clause.
    Handles both qualified (tbl.col = tbl.col) and unqualified (col = col) forms.
    Returns list of (left_alias, left_col, right_alias, right_col).
    """
    # Flatten multi-line WHERE to single string, split on AND
    flat = re.sub(r'\s+', ' ', where_clause).strip()

    # Split on AND (but not inside parentheses)
    parts = []
    depth, buf = 0, []
    for ch in flat:
        if ch == '(':
            depth += 1; buf.append(ch)
        elif ch == ')':
            depth -= 1; buf.append(ch)
        elif depth == 0 and flat[flat.find(''.join(buf)):].upper().lstrip().startswith('AND'):
            pass
        else:
            buf.append(ch)

    # Simpler: just split on ' and ' / ' AND '
    raw_parts = re.split(r'\bAND\b', flat, flags=re.IGNORECASE)

    # Reverse map: real_table -> alias (for column resolution)
    real_to_alias = {v: k for k, v in as_map.items()}

    join_preds = []
    for p in raw_parts:
        p = p.strip().rstrip(')')
        if '=' not in p or '<' in p or '>' in p:
            continue
        sides = p.split('=', 1)
        left_raw  = sides[0].strip().lstrip('(')
        right_raw = sides[1].strip().rstrip(')')

        # Skip non-equality or value comparisons
        if "'" in left_raw or "'" in right_raw:
            continue
        try:
            float(right_raw); continue
        except ValueError:
            pass

        # Resolve left side
        if '.' in left_raw:
            la = left_raw.split('.')[0].strip()
            lc = left_raw.split('.')[1].strip()
            if la not in as_map:
                continue
        else:
            lc = left_raw.strip()
            if '_sk' not in lc:
                continue
            cand_tbls = [t for t in COL_TO_TABLES.get(lc, []) if t in as_map.values()]
            if len(cand_tbls) != 1:
                continue
            la = real_to_alias.get(cand_tbls[0], cand_tbls[0])

        # Resolve right side
        if '.' in right_raw:
            ra = right_raw.split('.')[0].strip()
            rc = right_raw.split('.')[1].strip()
            if ra not in as_map:
                continue
        else:
            rc = right_raw.strip()
            if '_sk' not in rc:
                continue
            cand_tbls = [t for t in COL_TO_TABLES.get(rc, []) if t in as_map.values()]
            if len(cand_tbls) != 1:
                continue
            ra = real_to_alias.get(cand_tbls[0], cand_tbls[0])

        if la == ra:
            continue  # same table self-join
        if '_sk' not in lc and '_sk' not in rc:
            continue  # not a SK join

        join_preds.append((la, lc, ra, rc))

    return join_preds


# ── Simpli² algorithm ─────────────────────────────────────────────────────────

def simpli2_order(as_map, join_preds):
    """Returns list of aliases in Simpli² join order."""
    FK_FK = []
    FK_jg = {}
    complete_jg = {k: [] for k in as_map}

    for la, lc, ra, rc in join_preds:
        lt = as_map.get(la, la)
        rt = as_map.get(ra, ra)
        lpk = is_pk(lc, lt)
        rpk = is_pk(rc, rt)
        complete_jg[la].append(ra)
        complete_jg[ra].append(la)
        if not lpk and not rpk:
            FK_FK.append(la); FK_FK.append(ra)

    if not FK_FK:
        # All FK→PK: BFS ordered by table size
        tables = tt_sort(list(as_map.keys()), as_map, True)
        jg = {t: [] for t in tables}
        visited = {t: False for t in tables}
        for la, lc, ra, rc in join_preds:
            jg[la].append(ra); jg[ra].append(la)
        join_order = [tables[0]]
        cands = []
        cur = tables[0]
        while cur:
            visited[cur] = True
            for t in jg[cur]:
                if not visited[t] and t not in cands:
                    cands.append(t)
            cands = tt_sort(cands, as_map, False)
            cur = cands.pop(0) if cands else None
            if cur:
                join_order.append(cur)
        # Add any unvisited tables
        for t in as_map:
            if t not in join_order:
                join_order.append(t)
        return join_order

    FK_FK = list(set(FK_FK))
    for fk in FK_FK:
        FK_jg[fk] = []

    for la, lc, ra, rc in join_preds:
        if la in FK_FK: FK_jg[la].append(ra)
        if ra in FK_FK: FK_jg[ra].append(la)

    all_fk_cands = []
    FK_FK = tt_sort_g(FK_FK, as_map, False, FK_jg)
    for v in FK_jg.values():
        all_fk_cands.extend(v)
    for k in FK_jg:
        FK_jg[k] = tt_sort(FK_jg[k], as_map, False)
    for fk in FK_FK:
        FK_jg = update_jg(fk, FK_jg)

    visited = {k: False for k in as_map}
    join_order = [FK_FK[0]]
    visited[FK_FK[0]] = True

    for FK in FK_FK:
        visited[FK] = True
        cands = FK_jg[FK].copy()
        for tbl in cands:
            if tbl not in FK_FK and not visited[tbl]:
                visited[tbl] = True
                FK_jg = update_jg(tbl, FK_jg)
                join_order.append(tbl)
        if FK != FK_FK[0] and not cands:
            join_order.append(FK)

    # Add any tables not yet in the order
    for t in as_map:
        if t not in join_order:
            join_order.append(t)
    return join_order


# ── SQL rewriter ──────────────────────────────────────────────────────────────

def rewrite_query(query):
    if re.search(r'^\s*WITH\b', query, re.IGNORECASE | re.MULTILINE):
        return query, 'cte_skip'
    try:
        where_split = re.split(r'\bWHERE\b', query, maxsplit=1, flags=re.IGNORECASE)
        if len(where_split) < 2:
            return query, 'no_where'
        pre_where, after_where = where_split[0], where_split[1]

        from_split = re.split(r'\bFROM\b', pre_where, maxsplit=1, flags=re.IGNORECASE)
        if len(from_split) < 2:
            return query, 'no_from'
        select_part, from_clause = from_split[0], from_split[1].strip()

        as_map, alias_order = parse_from(from_clause)
        if len(as_map) < 2:
            return query, 'single_table'

        join_preds = extract_join_predicates(after_where, as_map)
        if not join_preds:
            return query, 'no_join_preds'

        new_order = simpli2_order(as_map, join_preds)

        alias_text = {a: orig for a, _, orig in alias_order}
        new_from_parts, seen = [], set()
        for alias in new_order:
            if alias in alias_text and alias not in seen:
                new_from_parts.append(alias_text[alias])
                seen.add(alias)
        for alias, _, orig in alias_order:
            if alias not in seen:
                new_from_parts.append(orig)

        new_from = ',\n '.join(new_from_parts)
        return select_part + 'FROM ' + new_from + '\nWHERE' + after_where, 'rewritten'

    except Exception as e:
        return query, f'error:{e}'


# ── Process all 99 queries ────────────────────────────────────────────────────

stats = {}
for i in range(1, 100):
    qfile = os.path.join(QUERY_DIR, f"query{i}.sql")
    if not os.path.exists(qfile):
        continue
    query = open(qfile).read()
    rewritten, status = rewrite_query(query)
    out_path = os.path.join(OUTPUT_DIR, f"query{i}.sql")
    with open(out_path, 'w') as f:
        f.write(f"-- Simpli² TPC-DS | query{i} | status: {status}\n")
        f.write(rewritten)
    key = 'error' if status.startswith('error') else status
    stats[key] = stats.get(key, 0) + 1
    sym = '✓' if status == 'rewritten' else ('~' if status == 'cte_skip' else '!')
    print(f"  [{sym}] query{i:>2}: {status}")

print(f"\n── Summary ────────────────────────────")
for k, v in sorted(stats.items()):
    print(f"  {k:<22}: {v}")
print(f"  Output: {OUTPUT_DIR}")
