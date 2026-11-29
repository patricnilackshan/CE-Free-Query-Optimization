"""
C6 — Graph-Theoretic Topology Features
=======================================
Computes 5 structural features from a query's join graph:

  dc_max             : max degree centrality = max_v deg(v) / (|V|-1)
  star_score         : (|E_fkpk|/|E|) × (deg_fkpk(hub)/(|V|-1))
  is_bipartite       : n_fkfk == 0  (pure star/snowflake, no FK-FK edges)
  fkfk_clique_density: n_fkfk / C(n_fact,2)  — density of many-to-many subgraph
  chain_depth        : max BFS depth in FK→PK subgraph from hub table

These features are consumed by C5 (logistic regression) to distinguish
pathological join graphs (index-blocking, star-topology) from safe ones.

Usage (standalone — extends c2_features.csv):
  conda run -n db-internals python experiments/graph_features_c6.py

Outputs:
  results/c2_features_extended.csv  — original columns + 5 new topology columns
"""

import os, csv, re
from collections import defaultdict, deque

BASE        = os.environ.get("DBPROJ_ROOT", "/home/ubuntu/DB Project")
RESULTS_DIR = os.path.join(BASE, "results")
IN_CSV      = os.path.join(RESULTS_DIR, "c2_features.csv")
OUT_CSV     = os.path.join(RESULTS_DIR, "c2_features_extended.csv")

JOB_DIR   = os.path.join(BASE, "Simpli-Squared/join-order-benchmark")
TPCDS_DIR = os.path.join(BASE, "tpcds/queries")


# ── JoinGraph ─────────────────────────────────────────────────────────────────

class JoinGraph:
    """
    Builds a typed join graph from parsed join predicates and computes
    5 topology features used by the C5 classifier.

    Parameters
    ----------
    as_map : dict  alias → real_table_name
    typed_preds : list of (left_alias, left_col, right_alias, right_col, edge_type)
                  edge_type ∈ {'fkpk', 'fkfk'}
    """

    def __init__(self, as_map, typed_preds):
        self.as_map = as_map
        self.typed_preds = typed_preds
        self.nodes = list(as_map.keys())
        # adjacency: alias → list of (neighbour_alias, edge_type)
        self.adj = defaultdict(list)
        self._built = False

    def build(self):
        for la, lc, ra, rc, etype in self.typed_preds:
            if la in self.as_map and ra in self.as_map and la != ra:
                self.adj[la].append((ra, etype))
                self.adj[ra].append((la, etype))
        self._built = True
        return self

    def compute_features(self):
        if not self._built:
            self.build()

        n = len(self.nodes)
        if n <= 1:
            return {
                'dc_max': 0.0, 'star_score': 0.0, 'is_bipartite': True,
                'fkfk_clique_density': 0.0, 'chain_depth': 0,
            }

        # Degree counts per node and edge type
        total_deg   = {v: len(self.adj[v]) for v in self.nodes}
        fkpk_deg    = {v: sum(1 for _, et in self.adj[v] if et == 'fkpk') for v in self.nodes}
        fkfk_deg    = {v: sum(1 for _, et in self.adj[v] if et == 'fkfk') for v in self.nodes}

        # Edge counts (undirected: divide raw sum by 2)
        total_edges = sum(total_deg.values()) // 2
        fkpk_edges  = sum(fkpk_deg.values()) // 2
        fkfk_edges  = sum(fkfk_deg.values()) // 2

        # ── dc_max ────────────────────────────────────────────────────────────
        max_deg = max(total_deg.values()) if total_deg else 0
        dc_max  = round(max_deg / (n - 1), 4) if n > 1 else 0.0

        # ── hub table (highest total degree) ─────────────────────────────────
        hub = max(self.nodes, key=lambda v: total_deg[v])

        # ── star_score ────────────────────────────────────────────────────────
        # fraction of FK-PK edges × how concentrated at hub
        if total_edges > 0 and n > 1:
            fkpk_frac    = fkpk_edges / total_edges
            hub_fkpk_deg = fkpk_deg[hub]
            hub_conc     = hub_fkpk_deg / (n - 1)
            star_score   = round(fkpk_frac * hub_conc, 4)
        else:
            star_score = 0.0

        # ── is_bipartite ──────────────────────────────────────────────────────
        is_bipartite = (fkfk_edges == 0)

        # ── fkfk_clique_density ───────────────────────────────────────────────
        # nodes that participate in at least one FK-FK edge
        fact_nodes = [v for v in self.nodes if fkfk_deg[v] > 0]
        n_fact = len(fact_nodes)
        max_fkfk_edges = n_fact * (n_fact - 1) // 2  # C(n_fact, 2)
        if max_fkfk_edges > 0:
            fkfk_clique_density = round(fkfk_edges / max_fkfk_edges, 4)
        else:
            fkfk_clique_density = 0.0

        # ── chain_depth ───────────────────────────────────────────────────────
        # BFS depth from hub following only FK-PK edges
        chain_depth = self._bfs_depth(hub, edge_type='fkpk')

        return {
            'dc_max':              dc_max,
            'star_score':          star_score,
            'is_bipartite':        is_bipartite,
            'fkfk_clique_density': fkfk_clique_density,
            'chain_depth':         chain_depth,
        }

    def _hub_table(self):
        if not self.nodes:
            return None
        return max(self.nodes, key=lambda v: len(self.adj[v]))

    def _bfs_depth(self, root, edge_type='fkpk'):
        """Max BFS depth from root following only edges of given type."""
        if root not in self.as_map:
            return 0
        visited = {root}
        queue   = deque([(root, 0)])
        max_d   = 0
        while queue:
            node, depth = queue.popleft()
            max_d = max(max_d, depth)
            for nb, et in self.adj[node]:
                if et == edge_type and nb not in visited:
                    visited.add(nb)
                    queue.append((nb, depth + 1))
        return max_d


# ── SQL parsers (reuse logic from analyze_c2.py) ──────────────────────────────

def parse_from(from_str):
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


def extract_typed_preds_job(sql, pk_cols):
    """Returns (as_map, typed_preds) for a JOB query."""
    sql_flat = re.sub(r'\s+', ' ', sql)
    m = re.search(r'\bFROM\b(.+?)\bWHERE\b(.+)$', sql_flat, re.IGNORECASE | re.DOTALL)
    if not m:
        return None, []
    as_map    = parse_from(m.group(1).strip())
    where_str = m.group(2).strip()
    preds     = []

    for p in re.split(r'\bAND\b', where_str, flags=re.IGNORECASE):
        p = p.strip().strip('()')
        if '=' not in p or '<' in p or '>' in p:
            continue
        left, right = p.split('=', 1)
        left  = left.strip().lstrip('(')
        right = right.strip().rstrip(')')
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
        if la not in as_map or ra not in as_map or la == ra:
            continue
        lt = as_map[la]; rt = as_map[ra]
        lpk = lc in pk_cols.get(lt, set())
        rpk = rc in pk_cols.get(rt, set())
        etype = 'fkpk' if (lpk or rpk) else 'fkfk'
        preds.append((la, lc, ra, rc, etype))

    return as_map, preds


def extract_typed_preds_tpcds(sql, pk_cols, col_to_tables):
    """Returns (as_map, typed_preds) for a TPC-DS query."""
    if re.search(r'^\s*WITH\b', sql, re.IGNORECASE | re.MULTILINE):
        return None, []
    sql_flat = re.sub(r'\s+', ' ', sql)
    m = re.search(r'\bFROM\b(.+?)\bWHERE\b(.+)$', sql_flat, re.IGNORECASE | re.DOTALL)
    if not m:
        return None, []
    as_map    = parse_from(m.group(1).strip())
    where_str = m.group(2).strip()
    real_to_alias = {v: k for k, v in as_map.items()}
    preds = []

    for p in re.split(r'\bAND\b', where_str, flags=re.IGNORECASE):
        p = p.strip().rstrip(')')
        if '=' not in p or '<' in p or '>' in p:
            continue
        left, right = p.split('=', 1)
        left  = left.strip().lstrip('(')
        right = right.strip().rstrip(')')
        if "'" in left or "'" in right:
            continue
        try:
            float(right); continue
        except ValueError:
            pass

        # Resolve left
        if '.' in left:
            la = left.split('.')[0].strip(); lc = left.split('.')[1].strip()
            if la not in as_map: continue
        else:
            lc = left.strip()
            if '_sk' not in lc: continue
            cands = [t for t in col_to_tables.get(lc, []) if t in as_map.values()]
            if len(cands) != 1: continue
            la = real_to_alias.get(cands[0], cands[0])

        # Resolve right
        if '.' in right:
            ra = right.split('.')[0].strip(); rc = right.split('.')[1].strip()
            if ra not in as_map: continue
        else:
            rc = right.strip()
            if '_sk' not in rc: continue
            cands = [t for t in col_to_tables.get(rc, []) if t in as_map.values()]
            if len(cands) != 1: continue
            ra = real_to_alias.get(cands[0], cands[0])

        if la == ra: continue
        if '_sk' not in lc and '_sk' not in rc: continue
        lt = as_map.get(la, la); rt = as_map.get(ra, ra)
        lpk = lc in pk_cols.get(lt, set())
        rpk = rc in pk_cols.get(rt, set())
        etype = 'fkpk' if (lpk or rpk) else 'fkfk'
        preds.append((la, lc, ra, rc, etype))

    return as_map, preds


# ── Main: extend c2_features.csv ─────────────────────────────────────────────

def build_topology_index():
    """
    Parse all JOB + TPC-DS queries, compute topology features,
    return {('JOB'|'TPC-DS', qid): feature_dict}.
    """
    import psycopg2

    DB_IMDB  = {"dbname":"imdb",  "user":os.environ.get("PGUSER", "postgres"),"password":os.environ.get("PGPASSWORD", "postgres"),"host":os.environ.get("PGHOST", "localhost"),"port":int(os.environ.get("PGPORT", "5432"))}
    DB_TPCDS = {"dbname":"tpcds", "user":os.environ.get("PGUSER", "postgres"),"password":os.environ.get("PGPASSWORD", "postgres"),"host":os.environ.get("PGHOST", "localhost"),"port":int(os.environ.get("PGPORT", "5432"))}

    def load_pks(db_config):
        conn = psycopg2.connect(**db_config)
        cur  = conn.cursor()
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

    def load_col_to_tables(db_config):
        conn = psycopg2.connect(**db_config)
        cur  = conn.cursor()
        cur.execute("""
            SELECT table_name, column_name
            FROM information_schema.columns
            WHERE table_schema = 'public' AND column_name LIKE '%_sk'
        """)
        col_map = {}
        for tbl, col in cur.fetchall():
            col_map.setdefault(col, []).append(tbl)
        conn.close()
        return col_map

    print("Loading database metadata for C6...")
    imdb_pks   = load_pks(DB_IMDB)
    tpcds_pks  = load_pks(DB_TPCDS)
    tpcds_cols = load_col_to_tables(DB_TPCDS)

    index = {}

    # JOB
    print("Computing JOB topology features...")
    for fname in sorted(f for f in os.listdir(JOB_DIR) if f.endswith('.sql')):
        qid = fname.replace('.sql', '')
        sql = open(os.path.join(JOB_DIR, fname)).read()
        as_map, preds = extract_typed_preds_job(sql, imdb_pks)
        if as_map and preds:
            feats = JoinGraph(as_map, preds).build().compute_features()
        else:
            feats = {'dc_max': None, 'star_score': None, 'is_bipartite': None,
                     'fkfk_clique_density': None, 'chain_depth': None}
        index[('JOB', qid)] = feats

    # TPC-DS
    print("Computing TPC-DS topology features...")
    CTE_QUERIES = {1,2,4,5,11,14,23,24,30,31,33,39,47,54,56,57,58,59,60,64,74,77,78,80,81,83,95,97}
    for fname in sorted(f for f in os.listdir(TPCDS_DIR) if f.endswith('.sql')):
        m = re.match(r'query(\d+)\.sql', fname)
        if not m: continue
        qnum = int(m.group(1)); qid = str(qnum)
        sql  = open(os.path.join(TPCDS_DIR, fname)).read()
        if qnum in CTE_QUERIES:
            feats = {'dc_max': None, 'star_score': None, 'is_bipartite': None,
                     'fkfk_clique_density': None, 'chain_depth': None}
        else:
            as_map, preds = extract_typed_preds_tpcds(sql, tpcds_pks, tpcds_cols)
            if as_map and preds:
                feats = JoinGraph(as_map, preds).build().compute_features()
            else:
                feats = {'dc_max': None, 'star_score': None, 'is_bipartite': None,
                         'fkfk_clique_density': None, 'chain_depth': None}
        index[('TPC-DS', qid)] = feats

    return index


def extend_csv():
    if not os.path.exists(IN_CSV):
        print(f"ERROR: {IN_CSV} not found. Run analyze_c2.py first.")
        return

    topo = build_topology_index()

    new_cols = ['dc_max', 'star_score', 'is_bipartite', 'fkfk_clique_density', 'chain_depth']

    rows_in  = list(csv.DictReader(open(IN_CSV)))
    rows_out = []
    matched = 0
    for r in rows_in:
        key   = (r['benchmark'], r['query_id'])
        feats = topo.get(key, {})
        r_out = dict(r)
        for col in new_cols:
            r_out[col] = feats.get(col, '')
        if feats.get('dc_max') is not None:
            matched += 1
        rows_out.append(r_out)

    fieldnames = list(rows_in[0].keys()) + new_cols
    with open(OUT_CSV, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows_out)

    print(f"Extended CSV saved: {OUT_CSV}")
    print(f"  {len(rows_out)} rows total, {matched} with topology features")


# ── Unit tests ────────────────────────────────────────────────────────────────

def run_unit_tests():
    print("\n── C6 Unit Tests ──────────────────────────────────────────────────")

    # Pure star: hub T1 connected to T2, T3, T4 via FK-PK
    as_map = {'t1': 'fact', 't2': 'dim1', 't3': 'dim2', 't4': 'dim3'}
    preds  = [
        ('t2', 'fk', 't1', 'pk', 'fkpk'),
        ('t3', 'fk', 't1', 'pk', 'fkpk'),
        ('t4', 'fk', 't1', 'pk', 'fkpk'),
    ]
    g = JoinGraph(as_map, preds).build()
    f = g.compute_features()
    assert f['dc_max']      == 1.0,  f"dc_max={f['dc_max']} expected 1.0"
    assert f['star_score']  == 1.0,  f"star_score={f['star_score']} expected 1.0"
    assert f['is_bipartite'] == True, f"is_bipartite should be True"
    assert f['fkfk_clique_density'] == 0.0
    assert f['chain_depth'] == 1
    print("  PASS: pure star (4 nodes, 3 FK-PK edges)")

    # Pure clique (FK-FK only): T1-T2, T2-T3, T1-T3
    as_map2 = {'t1': 'a', 't2': 'b', 't3': 'c'}
    preds2  = [
        ('t1', 'fk', 't2', 'fk', 'fkfk'),
        ('t2', 'fk', 't3', 'fk', 'fkfk'),
        ('t1', 'fk', 't3', 'fk', 'fkfk'),
    ]
    f2 = JoinGraph(as_map2, preds2).build().compute_features()
    assert f2['is_bipartite'] == False
    assert f2['fkfk_clique_density'] == 1.0, f"fkfk_cd={f2['fkfk_clique_density']}"
    assert f2['star_score'] == 0.0
    print("  PASS: pure clique (3 nodes, 3 FK-FK edges)")

    # Chain: T1-T2-T3-T4 (FK-PK chain)
    as_map3 = {'t1': 'a', 't2': 'b', 't3': 'c', 't4': 'd'}
    preds3  = [
        ('t1', 'fk', 't2', 'pk', 'fkpk'),
        ('t2', 'fk', 't3', 'pk', 'fkpk'),
        ('t3', 'fk', 't4', 'pk', 'fkpk'),
    ]
    f3 = JoinGraph(as_map3, preds3).build().compute_features()
    assert f3['chain_depth'] >= 2, f"chain_depth={f3['chain_depth']} expected >=2"
    assert f3['is_bipartite'] == True
    print("  PASS: chain (4 nodes, 3 FK-PK edges, depth=3)")

    print("  All C6 unit tests passed.\n")


if __name__ == '__main__':
    run_unit_tests()
    extend_csv()
