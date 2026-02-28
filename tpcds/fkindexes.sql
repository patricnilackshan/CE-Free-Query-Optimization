-- TPC-DS FK Indexes
-- Creates indexes on all _sk foreign key columns in fact tables.
-- Apply for the "indexed" benchmark scenario.
-- Analogous to imdb/fkindexes.sql for the JOB benchmark.
-- Run: psql -U postgres -d tpcds -f tpcds/fkindexes.sql

-- store_sales (2.88M rows)
CREATE INDEX IF NOT EXISTS idx_ss_sold_date_sk      ON store_sales(ss_sold_date_sk);
CREATE INDEX IF NOT EXISTS idx_ss_sold_time_sk      ON store_sales(ss_sold_time_sk);
CREATE INDEX IF NOT EXISTS idx_ss_item_sk           ON store_sales(ss_item_sk);
CREATE INDEX IF NOT EXISTS idx_ss_customer_sk       ON store_sales(ss_customer_sk);
CREATE INDEX IF NOT EXISTS idx_ss_cdemo_sk          ON store_sales(ss_cdemo_sk);
CREATE INDEX IF NOT EXISTS idx_ss_hdemo_sk          ON store_sales(ss_hdemo_sk);
CREATE INDEX IF NOT EXISTS idx_ss_addr_sk           ON store_sales(ss_addr_sk);
CREATE INDEX IF NOT EXISTS idx_ss_store_sk          ON store_sales(ss_store_sk);
CREATE INDEX IF NOT EXISTS idx_ss_promo_sk          ON store_sales(ss_promo_sk);

-- store_returns (287K rows)
CREATE INDEX IF NOT EXISTS idx_sr_returned_date_sk  ON store_returns(sr_returned_date_sk);
CREATE INDEX IF NOT EXISTS idx_sr_return_time_sk    ON store_returns(sr_return_time_sk);
CREATE INDEX IF NOT EXISTS idx_sr_item_sk           ON store_returns(sr_item_sk);
CREATE INDEX IF NOT EXISTS idx_sr_customer_sk       ON store_returns(sr_customer_sk);
CREATE INDEX IF NOT EXISTS idx_sr_cdemo_sk          ON store_returns(sr_cdemo_sk);
CREATE INDEX IF NOT EXISTS idx_sr_hdemo_sk          ON store_returns(sr_hdemo_sk);
CREATE INDEX IF NOT EXISTS idx_sr_addr_sk           ON store_returns(sr_addr_sk);
CREATE INDEX IF NOT EXISTS idx_sr_store_sk          ON store_returns(sr_store_sk);
CREATE INDEX IF NOT EXISTS idx_sr_reason_sk         ON store_returns(sr_reason_sk);

-- catalog_sales (1.44M rows)
CREATE INDEX IF NOT EXISTS idx_cs_sold_date_sk      ON catalog_sales(cs_sold_date_sk);
CREATE INDEX IF NOT EXISTS idx_cs_sold_time_sk      ON catalog_sales(cs_sold_time_sk);
CREATE INDEX IF NOT EXISTS idx_cs_ship_date_sk      ON catalog_sales(cs_ship_date_sk);
CREATE INDEX IF NOT EXISTS idx_cs_bill_customer_sk  ON catalog_sales(cs_bill_customer_sk);
CREATE INDEX IF NOT EXISTS idx_cs_bill_cdemo_sk     ON catalog_sales(cs_bill_cdemo_sk);
CREATE INDEX IF NOT EXISTS idx_cs_bill_hdemo_sk     ON catalog_sales(cs_bill_hdemo_sk);
CREATE INDEX IF NOT EXISTS idx_cs_bill_addr_sk      ON catalog_sales(cs_bill_addr_sk);
CREATE INDEX IF NOT EXISTS idx_cs_ship_customer_sk  ON catalog_sales(cs_ship_customer_sk);
CREATE INDEX IF NOT EXISTS idx_cs_ship_cdemo_sk     ON catalog_sales(cs_ship_cdemo_sk);
CREATE INDEX IF NOT EXISTS idx_cs_ship_hdemo_sk     ON catalog_sales(cs_ship_hdemo_sk);
CREATE INDEX IF NOT EXISTS idx_cs_ship_addr_sk      ON catalog_sales(cs_ship_addr_sk);
CREATE INDEX IF NOT EXISTS idx_cs_call_center_sk    ON catalog_sales(cs_call_center_sk);
CREATE INDEX IF NOT EXISTS idx_cs_catalog_page_sk   ON catalog_sales(cs_catalog_page_sk);
CREATE INDEX IF NOT EXISTS idx_cs_ship_mode_sk      ON catalog_sales(cs_ship_mode_sk);
CREATE INDEX IF NOT EXISTS idx_cs_warehouse_sk      ON catalog_sales(cs_warehouse_sk);
CREATE INDEX IF NOT EXISTS idx_cs_item_sk           ON catalog_sales(cs_item_sk);
CREATE INDEX IF NOT EXISTS idx_cs_promo_sk          ON catalog_sales(cs_promo_sk);

-- catalog_returns (143K rows)
CREATE INDEX IF NOT EXISTS idx_cr_returned_date_sk  ON catalog_returns(cr_returned_date_sk);
CREATE INDEX IF NOT EXISTS idx_cr_returned_time_sk  ON catalog_returns(cr_returned_time_sk);
CREATE INDEX IF NOT EXISTS idx_cr_item_sk           ON catalog_returns(cr_item_sk);
CREATE INDEX IF NOT EXISTS idx_cr_refunded_customer_sk ON catalog_returns(cr_refunded_customer_sk);
CREATE INDEX IF NOT EXISTS idx_cr_refunded_cdemo_sk ON catalog_returns(cr_refunded_cdemo_sk);
CREATE INDEX IF NOT EXISTS idx_cr_refunded_hdemo_sk ON catalog_returns(cr_refunded_hdemo_sk);
CREATE INDEX IF NOT EXISTS idx_cr_refunded_addr_sk  ON catalog_returns(cr_refunded_addr_sk);
CREATE INDEX IF NOT EXISTS idx_cr_returning_customer_sk ON catalog_returns(cr_returning_customer_sk);
CREATE INDEX IF NOT EXISTS idx_cr_returning_cdemo_sk ON catalog_returns(cr_returning_cdemo_sk);
CREATE INDEX IF NOT EXISTS idx_cr_returning_hdemo_sk ON catalog_returns(cr_returning_hdemo_sk);
CREATE INDEX IF NOT EXISTS idx_cr_returning_addr_sk ON catalog_returns(cr_returning_addr_sk);
CREATE INDEX IF NOT EXISTS idx_cr_call_center_sk    ON catalog_returns(cr_call_center_sk);
CREATE INDEX IF NOT EXISTS idx_cr_catalog_page_sk   ON catalog_returns(cr_catalog_page_sk);
CREATE INDEX IF NOT EXISTS idx_cr_ship_mode_sk      ON catalog_returns(cr_ship_mode_sk);
CREATE INDEX IF NOT EXISTS idx_cr_warehouse_sk      ON catalog_returns(cr_warehouse_sk);
CREATE INDEX IF NOT EXISTS idx_cr_reason_sk         ON catalog_returns(cr_reason_sk);

-- web_sales (719K rows)
CREATE INDEX IF NOT EXISTS idx_ws_sold_date_sk      ON web_sales(ws_sold_date_sk);
CREATE INDEX IF NOT EXISTS idx_ws_sold_time_sk      ON web_sales(ws_sold_time_sk);
CREATE INDEX IF NOT EXISTS idx_ws_ship_date_sk      ON web_sales(ws_ship_date_sk);
CREATE INDEX IF NOT EXISTS idx_ws_item_sk           ON web_sales(ws_item_sk);
CREATE INDEX IF NOT EXISTS idx_ws_bill_customer_sk  ON web_sales(ws_bill_customer_sk);
CREATE INDEX IF NOT EXISTS idx_ws_bill_cdemo_sk     ON web_sales(ws_bill_cdemo_sk);
CREATE INDEX IF NOT EXISTS idx_ws_bill_hdemo_sk     ON web_sales(ws_bill_hdemo_sk);
CREATE INDEX IF NOT EXISTS idx_ws_bill_addr_sk      ON web_sales(ws_bill_addr_sk);
CREATE INDEX IF NOT EXISTS idx_ws_ship_customer_sk  ON web_sales(ws_ship_customer_sk);
CREATE INDEX IF NOT EXISTS idx_ws_ship_cdemo_sk     ON web_sales(ws_ship_cdemo_sk);
CREATE INDEX IF NOT EXISTS idx_ws_ship_hdemo_sk     ON web_sales(ws_ship_hdemo_sk);
CREATE INDEX IF NOT EXISTS idx_ws_ship_addr_sk      ON web_sales(ws_ship_addr_sk);
CREATE INDEX IF NOT EXISTS idx_ws_ship_mode_sk      ON web_sales(ws_ship_mode_sk);
CREATE INDEX IF NOT EXISTS idx_ws_warehouse_sk      ON web_sales(ws_warehouse_sk);
CREATE INDEX IF NOT EXISTS idx_ws_web_page_sk       ON web_sales(ws_web_page_sk);
CREATE INDEX IF NOT EXISTS idx_ws_web_site_sk       ON web_sales(ws_web_site_sk);
CREATE INDEX IF NOT EXISTS idx_ws_promo_sk          ON web_sales(ws_promo_sk);

-- web_returns (71K rows)
CREATE INDEX IF NOT EXISTS idx_wr_returned_date_sk  ON web_returns(wr_returned_date_sk);
CREATE INDEX IF NOT EXISTS idx_wr_returned_time_sk  ON web_returns(wr_returned_time_sk);
CREATE INDEX IF NOT EXISTS idx_wr_item_sk           ON web_returns(wr_item_sk);
CREATE INDEX IF NOT EXISTS idx_wr_refunded_customer_sk ON web_returns(wr_refunded_customer_sk);
CREATE INDEX IF NOT EXISTS idx_wr_refunded_cdemo_sk ON web_returns(wr_refunded_cdemo_sk);
CREATE INDEX IF NOT EXISTS idx_wr_refunded_hdemo_sk ON web_returns(wr_refunded_hdemo_sk);
CREATE INDEX IF NOT EXISTS idx_wr_refunded_addr_sk  ON web_returns(wr_refunded_addr_sk);
CREATE INDEX IF NOT EXISTS idx_wr_returning_customer_sk ON web_returns(wr_returning_customer_sk);
CREATE INDEX IF NOT EXISTS idx_wr_returning_cdemo_sk ON web_returns(wr_returning_cdemo_sk);
CREATE INDEX IF NOT EXISTS idx_wr_returning_hdemo_sk ON web_returns(wr_returning_hdemo_sk);
CREATE INDEX IF NOT EXISTS idx_wr_returning_addr_sk ON web_returns(wr_returning_addr_sk);
CREATE INDEX IF NOT EXISTS idx_wr_web_page_sk       ON web_returns(wr_web_page_sk);
CREATE INDEX IF NOT EXISTS idx_wr_reason_sk         ON web_returns(wr_reason_sk);

-- inventory (11.7M rows)
CREATE INDEX IF NOT EXISTS idx_inv_date_sk          ON inventory(inv_date_sk);
CREATE INDEX IF NOT EXISTS idx_inv_item_sk          ON inventory(inv_item_sk);
CREATE INDEX IF NOT EXISTS idx_inv_warehouse_sk     ON inventory(inv_warehouse_sk);

-- customer (FK columns to dimension tables — used in many queries)
CREATE INDEX IF NOT EXISTS idx_c_current_addr_sk    ON customer(c_current_addr_sk);
CREATE INDEX IF NOT EXISTS idx_c_current_cdemo_sk   ON customer(c_current_cdemo_sk);
CREATE INDEX IF NOT EXISTS idx_c_current_hdemo_sk   ON customer(c_current_hdemo_sk);
