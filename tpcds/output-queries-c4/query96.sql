-- Simpli² C4 TPC-DS | query96 | status: rewritten
-- start query 1 in stream 0 using template query96.tpl
select  count(*) 
FROM store_sales,
 time_dim,
 household_demographics,
 store
WHERE ss_sold_time_sk = time_dim.t_time_sk   
    and ss_hdemo_sk = household_demographics.hd_demo_sk 
    and ss_store_sk = s_store_sk
    and time_dim.t_hour = 8
    and time_dim.t_minute >= 30
    and household_demographics.hd_dep_count = 5
    and store.s_store_name = 'ese'
order by count(*)
limit 100;

-- end query 1 in stream 0 using template query96.tpl
