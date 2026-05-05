"""
C4 — Statistics-Enriched Cost Model
=====================================
Replaces Simpli²'s `|FK| / 2^T` sort key with a selectivity-weighted key
derived from PostgreSQL column statistics (pg_stats).

Key formula:
  sel(A.col = B.col) = [1 / max(NDV_A, NDV_B)] × (1 - null_frac_A) × (1 - null_frac_B)
  key_c4(T, J)       = |T| × min_{B ∈ J} sel(T, B)

where NDV = number of distinct values (from pg_stats.n_distinct, handling
PostgreSQL's negative fractional encoding).

Falls back to raw |T| ordering when:
  - J is empty (first table, no joins yet)
  - pg_stats has no entry for a column (table never ANALYZEd)

Usage (module — imported by simpli2_tpcds_c4.py):
  from cost_model_c4 import StatsCache, tt_sort_c4
"""

import psycopg2
from typing import Optional

DEFAULT_NDV       = 1000   # fallback when pg_stats has no entry
DEFAULT_NULL_FRAC = 0.0


# ── StatsCache ────────────────────────────────────────────────────────────────

class StatsCache:
    """
    Loads pg_stats for join columns in a single batch query per session.
    Caches results to avoid repeated DB round-trips.
    """

    def __init__(self, conn):
        self._conn  = conn
        self._cache = {}   # (real_table, col) → {n_distinct, null_frac, correlation}

    def prefetch(self, table_col_pairs):
        """
        Batch-load statistics for all (real_table, col) pairs.
        table_col_pairs: list of (real_table_name, column_name)
        """
        missing = [(t, c) for t, c in table_col_pairs if (t, c) not in self._cache]
        if not missing:
            return

        tables = list({t for t, _ in missing})
        cols   = list({c for _, c in missing})

        cur = self._conn.cursor()
        cur.execute("""
            SELECT tablename, attname, n_distinct, null_frac, correlation
            FROM pg_stats
            WHERE schemaname = 'public'
              AND tablename  = ANY(%s)
              AND attname    = ANY(%s)
        """, (tables, cols))

        for row in cur.fetchall():
            tbl, col, nd, nf, corr = row
            self._cache[(tbl, col)] = {
                'n_distinct':  nd   if nd   is not None else -0.001,
                'null_frac':   nf   if nf   is not None else DEFAULT_NULL_FRAC,
                'correlation': corr if corr is not None else 0.0,
            }
        cur.close()

    def get(self, real_table, col):
        """Returns stats dict; defaults if not found."""
        return self._cache.get((real_table, col), {
            'n_distinct':  -0.001,
            'null_frac':   DEFAULT_NULL_FRAC,
            'correlation': 0.0,
        })


# ── Core statistics functions ─────────────────────────────────────────────────

def ndv_actual(stats_row, table_size):
    """
    Convert pg_stats.n_distinct to an absolute distinct-value count.

    PostgreSQL encoding:
      n_distinct > 0  → absolute count  (e.g. 1000 means exactly 1000 distinct values)
      n_distinct < 0  → fraction of rows (e.g. -0.5 means 50% distinct)
      n_distinct = 0  → unknown (return 1 to avoid division by zero)
    """
    nd = stats_row.get('n_distinct', -0.001)
    if nd > 0:
        return float(nd)
    elif nd < 0:
        return max(1.0, abs(nd) * table_size)
    return 1.0


def join_selectivity(stats_A, size_A, stats_B, size_B):
    """
    Estimate sel(A.col = B.col) under attribute-value independence.

    Formula:
      sel = [1 / max(NDV_A, NDV_B)] × (1 - null_frac_A) × (1 - null_frac_B)

    Derived from first principles:
      - Probability a random A-value matches any given B-value = 1/NDV_B
      - max in denominator accounts for the smaller domain being the bottleneck
      - Null fractions reduce the effective join fraction

    Returns selectivity in (0, 1].
    """
    ndv_a = ndv_actual(stats_A, size_A)
    ndv_b = ndv_actual(stats_B, size_B)
    sel   = 1.0 / max(ndv_a, ndv_b, 1.0)
    nf_a  = stats_A.get('null_frac', DEFAULT_NULL_FRAC)
    nf_b  = stats_B.get('null_frac', DEFAULT_NULL_FRAC)
    return sel * (1.0 - nf_a) * (1.0 - nf_b)


def index_factor(stats_row):
    """
    Penalty multiplier for index benefit when computing indexed cost.
    Uses pg_stats.correlation: physical order vs logical order.

    correlation ≈ 1.0  → clustered (sequential read)  → low random I/O → factor near 0
    correlation ≈ 0.0  → random order (random read)   → high random I/O → factor near 1

    Formula: index_factor = 1 - |correlation|
    (higher correlation → lower effective cost because index scan is efficient)
    """
    corr = abs(stats_row.get('correlation', 0.0))
    return 1.0 - corr


# ── C4 sort key ───────────────────────────────────────────────────────────────

def c4_sort_key(alias, as_map, join_preds_typed, joined_set,
                stats_cache, tt_dict, indexed=False):
    """
    Compute the C4 cost key for table `alias` given already-joined tables.

    join_preds_typed: list of (la, lc, ra, rc, etype) — same format as C6

    Returns: float sort key (lower = join this table earlier)
    """
    real_table = as_map.get(alias, alias)
    table_size = tt_dict.get(real_table, tt_dict.get(alias, 1))

    # Find join columns connecting this table to already-joined tables
    join_sels = []
    for la, lc, ra, rc, _ in join_preds_typed:
        if la == alias and ra in joined_set:
            nb_alias  = ra
            my_col    = lc
            nb_col    = rc
        elif ra == alias and la in joined_set:
            nb_alias  = la
            my_col    = rc
            nb_col    = lc
        else:
            continue

        nb_real  = as_map.get(nb_alias, nb_alias)
        nb_size  = tt_dict.get(nb_real, tt_dict.get(nb_alias, 1))

        my_stats = stats_cache.get(real_table, my_col)
        nb_stats = stats_cache.get(nb_real, nb_col)

        sel = join_selectivity(my_stats, table_size, nb_stats, nb_size)
        join_sels.append(sel)

    if not join_sels:
        # No join connects to already-joined tables → fall back to raw size
        return float(table_size)

    min_sel = min(join_sels)  # most selective join to already-joined set

    if indexed:
        # Weight by index correlation: lower correlation → more random I/O → higher cost
        real_stats = stats_cache.get(real_table, list(
            lc if la == alias else rc
            for la, lc, ra, rc, _ in join_preds_typed if la == alias or ra == alias
        )[0] if join_preds_typed else '')
        idx_f = index_factor(real_stats)
        return table_size * min_sel * (0.5 + 0.5 * idx_f)  # blend: partial index benefit

    return float(table_size) * min_sel


def tt_sort_c4(tables, as_map, join_preds_typed, joined_set,
               stats_cache, tt_dict, indexed=False):
    """
    Replacement for tt_sort() in simpli2_order().
    Sorts candidate tables by C4 cost key (ascending = cheapest first).

    Parameters
    ----------
    tables          : list of alias strings to sort
    as_map          : alias → real_table
    join_preds_typed: list of (la, lc, ra, rc, etype)
    joined_set      : set of already-joined aliases
    stats_cache     : StatsCache instance
    tt_dict         : {real_table: row_count}
    indexed         : whether FK indexes are present

    Returns sorted list of aliases.
    """
    # Prefetch statistics for all join columns in this query
    all_pairs = []
    for la, lc, ra, rc, _ in join_preds_typed:
        all_pairs.append((as_map.get(la, la), lc))
        all_pairs.append((as_map.get(ra, ra), rc))
    stats_cache.prefetch(all_pairs)

    return sorted(tables, key=lambda a: c4_sort_key(
        a, as_map, join_preds_typed, joined_set, stats_cache, tt_dict, indexed
    ))


# ── Unit tests ────────────────────────────────────────────────────────────────

def run_unit_tests():
    print("\n── C4 Unit Tests ──────────────────────────────────────────────────")

    # Test ndv_actual
    assert ndv_actual({'n_distinct': 1000.0}, 5000) == 1000.0, "positive NDV"
    assert ndv_actual({'n_distinct': -0.5},   5000) == 2500.0, "fractional NDV"
    assert ndv_actual({'n_distinct': 0.0},    5000) == 1.0,    "zero NDV → 1"
    print("  PASS: ndv_actual handles positive, fractional, zero")

    # Test join_selectivity
    s1 = {'n_distinct': 1000.0, 'null_frac': 0.0}
    s2 = {'n_distinct': 500.0,  'null_frac': 0.0}
    sel = join_selectivity(s1, 10000, s2, 5000)
    assert abs(sel - 1/1000) < 1e-9, f"sel={sel} expected {1/1000}"
    print("  PASS: join_selectivity = 1/max(NDV_A, NDV_B)")

    # Null fraction reduces selectivity
    s3 = {'n_distinct': 100.0, 'null_frac': 0.5}
    s4 = {'n_distinct': 100.0, 'null_frac': 0.0}
    sel2 = join_selectivity(s3, 1000, s4, 1000)
    assert abs(sel2 - (1/100 * 0.5)) < 1e-9, f"null_frac adjustment failed: sel2={sel2}"
    print("  PASS: join_selectivity adjusts for null_frac")

    # index_factor: corr=1 → factor=0, corr=0 → factor=1
    assert index_factor({'correlation': 1.0}) == 0.0
    assert index_factor({'correlation': 0.0}) == 1.0
    assert index_factor({'correlation': 0.5}) == 0.5
    print("  PASS: index_factor(correlation)")

    print("  All C4 unit tests passed.\n")


if __name__ == '__main__':
    run_unit_tests()
