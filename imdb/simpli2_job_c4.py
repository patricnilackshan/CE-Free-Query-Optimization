"""
C4-Enhanced Simpli² JOB Adapter
=====================================
Extends the original Simpli-Squared algorithm (simplycity-Simplified.py)
by replacing the raw table-size sort key `|FK|` with a selectivity-weighted
sort key from C4:

  key_c4(T, joined_set) = |T| × min_{B ∈ joined_set} sel(T, B)

where sel(T,B) uses NDV and null_frac from pg_stats.

JOB-specific:
- FK detection: join predicate with `.id` on one side → FK→PK; both sides _id → FK→FK
- FROM clause format: `table AS alias` (explicit AS keyword)
- Queries in Simpli-Squared/join-order-benchmark/
- Output to Simpli-Squared/output-queries-c4/
"""

import os, re, sys, psycopg2
from operator import itemgetter
from collections import OrderedDict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'experiments'))
from cost_model_c4 import StatsCache, tt_sort_c4 as _tt_sort_c4

DB = {"dbname": "imdb", "user": os.environ.get("PGUSER", "postgres"), "host": os.environ.get("PGHOST", "localhost"),
      "port": int(os.environ.get("PGPORT", "5432")), "password": os.environ.get("PGPASSWORD", "postgres")}

BASE       = "/home/ubuntu/DB Project"
QUERY_DIR  = os.path.join(BASE, "Simpli-Squared", "join-order-benchmark")
OUTPUT_DIR = os.path.join(BASE, "Simpli-Squared", "output-queries-c4")
os.makedirs(OUTPUT_DIR, exist_ok=True)

conn = psycopg2.connect(**DB)
conn.autocommit = True
cur  = conn.cursor()

# ── Load table sizes ─────────────────────────────────────────────────────────
print("Loading table sizes...")
cur.execute("SELECT relname, n_live_tup FROM pg_stat_user_tables ORDER BY relname")
TT_dict = {r[0]: r[1] for r in cur.fetchall()}
for tbl, cnt in list(TT_dict.items()):
    if cnt == 0:
        cur.execute(f"SELECT COUNT(*) FROM {tbl}")
        TT_dict[tbl] = cur.fetchone()[0]

# Fallback: hardcoded sizes from original paper (used if pg_stat returns zero)
HARDCODED = {
    "aka_name": 901343, "aka_title": 361472, "cast_info": 36244344,
    "char_name": 3140339, "company_name": 234997, "company_type": 4,
    "comp_cast_type": 4, "complete_cast": 135086, "info_type": 113,
    "keyword": 134170, "kind_type": 7, "link_type": 18,
    "movie_companies": 2609129, "movie_info_idx": 1380035,
    "movie_keyword": 4523930, "movie_link": 29997, "name": 4167491,
    "role_type": 12, "title": 2528312, "movie_info": 14835720,
    "person_info": 2963664,
}
for tbl, size in HARDCODED.items():
    if TT_dict.get(tbl, 0) == 0:
        TT_dict[tbl] = size

# ── C4: Statistics cache ───────────────────────────────────────────────────────
stats_cache = StatsCache(conn)
print(f"  {len(TT_dict)} tables loaded\n")


# ── Helpers ───────────────────────────────────────────────────────────────────

def is_pk(col):
    """In JOB/IMDB, the PK column is always named 'id'."""
    return col == 'id'


def parse_from(from_str):
    """Parse JOB FROM clause: each entry is 'table AS alias'."""
    as_map, order = {}, []
    for entry in from_str.split(','):
        entry = entry.strip()
        if not entry:
            continue
        parts = entry.split()
        # formats: "table AS alias" or "table alias"
        if len(parts) >= 3 and parts[1].upper() == 'AS':
            tbl, alias = parts[0], parts[2]
        elif len(parts) == 2:
            tbl, alias = parts[0], parts[1]
        elif len(parts) == 1:
            tbl = alias = parts[0]
        else:
            tbl, alias = parts[0], parts[-1]
        as_map[alias] = tbl
        order.append((alias, tbl, entry))
    return as_map, order


def extract_join_predicates(where_clause, as_map):
    """
    Extract join predicates from WHERE clause.
    A predicate is a join if both sides have 'alias.column' form and
    at least one column is an id column (contains 'id').
    """
    flat = re.sub(r'\s+', ' ', where_clause).strip()
    raw_parts = re.split(r'\bAND\b', flat, flags=re.IGNORECASE)
    join_preds = []

    for p in raw_parts:
        p = p.strip().rstrip(')')
        if '=' not in p or '<' in p or '>' in p:
            continue
        sides = p.split('=', 1)
        left_raw  = sides[0].strip().lstrip('(')
        right_raw = sides[1].strip().rstrip(')')

        if "'" in left_raw or "'" in right_raw:
            continue
        try:
            float(right_raw); continue
        except ValueError:
            pass

        if '.' not in left_raw or '.' not in right_raw:
            continue

        la = left_raw.split('.')[0].strip()
        lc = left_raw.split('.')[1].strip()
        ra = right_raw.split('.')[0].strip()
        rc = right_raw.split('.')[1].strip()

        if la not in as_map or ra not in as_map:
            continue
        if la == ra:
            continue

        # JOB join predicates always involve an 'id' column on at least one side
        if 'id' not in lc and 'id' not in rc:
            continue

        join_preds.append((la, lc, ra, rc))

    return join_preds


def extract_typed_preds(join_preds, as_map):
    """Annotate each predicate with edge type ('fkpk' or 'fkfk')."""
    typed = []
    for la, lc, ra, rc in join_preds:
        lpk = is_pk(lc)
        rpk = is_pk(rc)
        etype = 'fkpk' if (lpk or rpk) else 'fkfk'
        typed.append((la, lc, ra, rc, etype))
    return typed


def tt_sort(tbls, as_map, reverse):
    sizes = {t: TT_dict.get(as_map.get(t, t), 0) for t in tbls}
    return list(OrderedDict(sorted(sizes.items(), key=itemgetter(1),
                                   reverse=reverse)).keys())


def tt_sort_g(tbls, as_map, reverse, fk_jg):
    sizes = {t: TT_dict.get(as_map.get(t, t), 0) for t in tbls}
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


# ── C4-enhanced sort ──────────────────────────────────────────────────────────

def c4_sort(tbls, as_map, typed_preds, joined_set, reverse=False):
    if not joined_set:
        return tt_sort(tbls, as_map, reverse)
    sorted_asc = _tt_sort_c4(tbls, as_map, typed_preds, joined_set,
                              stats_cache, TT_dict, indexed=False)
    return list(reversed(sorted_asc)) if reverse else sorted_asc


# ── C4-enhanced Simpli² algorithm ────────────────────────────────────────────

def simpli2_order_c4(as_map, join_preds):
    """Simpli² join ordering with C4 selectivity-aware sort."""
    typed_preds = extract_typed_preds(join_preds, as_map)

    FK_FK = []
    FK_jg = {}

    for la, lc, ra, rc in join_preds:
        lpk = is_pk(lc); rpk = is_pk(rc)
        if not lpk and not rpk:
            FK_FK.append(la); FK_FK.append(ra)

    if not FK_FK:
        # All FK→PK: BFS with C4-aware candidate sorting
        tables = tt_sort(list(as_map.keys()), as_map, True)
        jg = {t: [] for t in tables}
        visited = {t: False for t in tables}
        for la, lc, ra, rc in join_preds:
            jg[la].append(ra); jg[ra].append(la)

        join_order = [tables[0]]
        joined_set = {tables[0]}
        cands = []
        cur_t = tables[0]
        while cur_t:
            visited[cur_t] = True
            for t in jg[cur_t]:
                if not visited[t] and t not in cands:
                    cands.append(t)
            cands = c4_sort(cands, as_map, typed_preds, joined_set, reverse=False)
            cur_t = cands.pop(0) if cands else None
            if cur_t:
                join_order.append(cur_t)
                joined_set.add(cur_t)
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

    FK_FK = tt_sort_g(FK_FK, as_map, False, FK_jg)
    for k in FK_jg:
        FK_jg[k] = tt_sort(FK_jg[k], as_map, False)
    for fk in FK_FK:
        FK_jg = update_jg(fk, FK_jg)

    visited = {k: False for k in as_map}
    join_order = [FK_FK[0]]
    joined_set = {FK_FK[0]}
    visited[FK_FK[0]] = True

    for FK in FK_FK:
        visited[FK] = True
        cands = FK_jg[FK].copy()
        non_fk_cands = [t for t in cands if t not in FK_FK and not visited[t]]
        non_fk_sorted = c4_sort(non_fk_cands, as_map, typed_preds, joined_set)
        for tbl in non_fk_sorted:
            visited[tbl] = True
            FK_jg = update_jg(tbl, FK_jg)
            join_order.append(tbl)
            joined_set.add(tbl)
        if FK != FK_FK[0] and not cands:
            join_order.append(FK)
            joined_set.add(FK)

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

        new_order = simpli2_order_c4(as_map, join_preds)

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


# ── Process all JOB queries ───────────────────────────────────────────────────

FILES = [
    '1a','1b','1c','1d','2a','2b','2c','2d','3a','3b','3c',
    '4a','4b','4c','5a','5b','5c','6a','6b','6c','6d','6e','6f',
    '7a','7b','7c','8a','8b','8c','8d','9a','9b','9c','9d',
    '10a','10b','10c','11a','11b','11c','11d','12a','12b','12c',
    '13a','13b','13c','13d','14a','14b','14c','15a','15b','15c','15d',
    '16a','16b','16c','16d','17a','17b','17c','17d','17e','17f',
    '18a','18b','18c','19a','19b','19c','19d','20a','20b','20c',
    '21a','21b','21c','22a','22b','22c','22d','23a','23b','23c',
    '24a','24b','25a','25b','25c','26a','26b','26c','27a','27b','27c',
    '28a','28b','28c','29a','29b','29c','30a','30b','30c',
    '31a','31b','31c','32a','32b','33a','33b','33c',
]

stats = {}
for file in FILES:
    qfile = os.path.join(QUERY_DIR, f"{file}.sql")
    if not os.path.exists(qfile):
        continue
    query = open(qfile).read()
    rewritten, status = rewrite_query(query)
    out_path = os.path.join(OUTPUT_DIR, f"{file}.sql")
    with open(out_path, 'w') as f:
        f.write(f"-- Simpli² C4 JOB | {file} | status: {status}\n")
        f.write(rewritten)
    key = 'error' if status.startswith('error') else status
    stats[key] = stats.get(key, 0) + 1
    sym = '✓' if status == 'rewritten' else ('~' if status == 'cte_skip' else '!')
    print(f"  [{sym}] {file:>4}: {status}")

conn.close()
print(f"\n── Summary ────────────────────────────")
for k, v in sorted(stats.items()):
    print(f"  {k:<22}: {v}")
print(f"  Output: {OUTPUT_DIR}")
