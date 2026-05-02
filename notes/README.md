# `notes/` — Investigation Notes

| File | Description |
|------|-------------|
| `28b_analysis.txt` | Why JOB Q28b times out under PG-Native default settings (`join_collapse_limit = 8`) but completes in 1.49s under Simpli²'s forced order. Demonstrates that PG's optimizer can pick *worse* plans when given more search freedom on `!=` predicates. |
| `timeout_plans.txt` | EXPLAIN plans for all 20 catastrophic timeouts (9 JOB-IX algorithmic timeouts + 11 TPC-DS NI rewriter parse failures). |
| `tpcds_failure_categorization.txt` | Per-query categorization of the 25 TPC-DS Simpli² failures: 19 PARSE_ERROR + 6 PLAN_ERROR. **None are algorithmic timeouts.** |
| `q14a_cache_state.txt` | EXPLAIN ANALYZE of Q14a in two cache states. Identifies the 454k-loop nested-loop join with title PK index as the slowdown mechanism. |
