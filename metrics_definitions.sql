-- KPI views for the UCI Online Retail warehouse (DuckDB).
-- pipeline.py runs this file after building fact_sales, dim_product, dim_customer.
--
-- Shared rules (details in metrics_documentation.md):
--   * Revenue is NET: cancellation lines ("C" invoices) are negative and stay in.
--   * Money is rounded to 2 decimals before any "> 0" test (float leftovers like 1e-13 exist).
--   * A customer is "active" in a month if their net revenue that month is > 0.
--   * The last month in the data (Dec 2011, ends Dec 9) is partial: is_partial_month = true.
--     It is the last month of the extract, not "last invoice before month end"
--     (Dec 2010 ends Dec 23 for Christmas but is a complete month).


-- Helper: one row per known customer per month with any activity.
-- The single place the "active" rule is defined.
CREATE OR REPLACE VIEW customer_monthly AS
SELECT customer_id,
       invoice_month,
       round(sum(line_revenue), 2) AS net_revenue,
       round(sum(line_revenue), 2) > 0 AS is_active
FROM fact_sales
WHERE customer_id IS NOT NULL
GROUP BY customer_id, invoice_month;


-- KPI 1: monthly net revenue (all rows, including no-customer and non-product lines).
CREATE OR REPLACE VIEW kpi_monthly_revenue AS
SELECT invoice_month,
       round(sum(line_revenue) FILTER (WHERE NOT is_cancellation), 2) AS gross_sales,
       round(coalesce(sum(line_revenue) FILTER (WHERE is_cancellation), 0), 2) AS cancellations,
       round(sum(line_revenue), 2) AS net_revenue,
       invoice_month = (SELECT max(invoice_month) FROM fact_sales) AS is_partial_month
FROM fact_sales
GROUP BY invoice_month;


-- KPI 2: monthly retention = % of customers active in month M-1 who are also active in month M.
-- M-1 is matched by calendar (+ 1 month), not "previous row", so only consecutive months count.
-- Starts at Jan 2011 (Dec 2010 has no M-1 in the data).
CREATE OR REPLACE VIEW kpi_monthly_retention AS
WITH active AS (
    SELECT customer_id, invoice_month
    FROM customer_monthly
    WHERE is_active
),
last_month AS (
    SELECT max(invoice_month) AS month FROM fact_sales
)
SELECT CAST(prev.invoice_month + INTERVAL 1 MONTH AS DATE) AS invoice_month,
       count(*) AS customers_prev_month,
       count(cur.customer_id) AS customers_retained,
       round(count(cur.customer_id) / count(*), 4) AS retention_rate,
       CAST(prev.invoice_month + INTERVAL 1 MONTH AS DATE) = (SELECT month FROM last_month) AS is_partial_month
FROM active prev
LEFT JOIN active cur
       ON cur.customer_id = prev.customer_id
      AND cur.invoice_month = prev.invoice_month + INTERVAL 1 MONTH
WHERE prev.invoice_month < (SELECT month FROM last_month)  -- the last month has no M+1
GROUP BY prev.invoice_month;


-- KPI 3: average order value = net revenue / distinct non-cancelled invoices.
-- Same numerator as KPI 1, so aov = KPI 1 net revenue / orders. No invoice spans two months,
-- so overall AOV = sum(net_revenue) / sum(orders).
CREATE OR REPLACE VIEW kpi_monthly_aov AS
SELECT invoice_month,
       round(sum(line_revenue), 2) AS net_revenue,
       count(DISTINCT invoice_no) FILTER (WHERE NOT is_cancellation) AS orders,
       round(sum(line_revenue) / count(DISTINCT invoice_no) FILTER (WHERE NOT is_cancellation), 2) AS aov,
       invoice_month = (SELECT max(invoice_month) FROM fact_sales) AS is_partial_month
FROM fact_sales
GROUP BY invoice_month;


-- KPI 4: observed revenue per customer (CLV proxy, not true CLV: no margin, no churn model,
-- and late joiners have had less time to spend). Known customers only.
CREATE OR REPLACE VIEW kpi_customer_revenue AS
WITH per_customer AS (
    SELECT customer_id,
           round(sum(line_revenue), 2) AS net_revenue,
           count(DISTINCT invoice_no) FILTER (WHERE NOT is_cancellation) AS orders
    FROM fact_sales
    WHERE customer_id IS NOT NULL
    GROUP BY customer_id
),
activity AS (
    SELECT customer_id, count(*) FILTER (WHERE is_active) AS active_months
    FROM customer_monthly
    GROUP BY customer_id
)
SELECT c.customer_id,
       c.country,
       c.first_purchase_month,
       p.net_revenue,
       p.orders,
       a.active_months
FROM dim_customer c
JOIN per_customer p ON p.customer_id = c.customer_id
JOIN activity a ON a.customer_id = c.customer_id;


-- KPI 5: top products by net revenue (product lines only; postage, fees, etc. excluded).
-- Every product is ranked; the dashboard shows the top N.
CREATE OR REPLACE VIEW kpi_top_products AS
SELECT f.stock_code,
       p.description,
       round(sum(f.line_revenue), 2) AS net_revenue,
       CAST(sum(f.quantity) AS BIGINT) AS net_quantity,  -- sum() gives HUGEINT; pandas reads that as float
       count(DISTINCT f.invoice_no) FILTER (WHERE NOT f.is_cancellation) AS orders,
       rank() OVER (ORDER BY sum(f.line_revenue) DESC) AS revenue_rank
FROM fact_sales f
JOIN dim_product p ON p.stock_code = f.stock_code
WHERE f.is_product
GROUP BY f.stock_code, p.description;
