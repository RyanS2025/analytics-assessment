# Metrics documentation

All five KPIs are SQL views in `metrics_definitions.sql`. `python pipeline.py` rebuilds them in `retail.duckdb` on every run, and the dashboard only reads these views. To query one by hand:

```sql
SELECT * FROM kpi_monthly_revenue ORDER BY invoice_month;
```

**Data window:** 2010-12-01 to 2011-12-09, 13 calendar months. Dec 2011 is partial (9 days).

## Shared rules

| Rule | What it means | Why |
|---|---|---|
| **Net revenue** | `line_revenue = quantity × unit_price`, summed over sales **and** cancellations (cancellations are negative) | The two largest orders (£77k and £168k) were cancelled within ~15 min; gross revenue would count them |
| **Revenue KPIs use every row** | KPIs 1, 3, and 5 include rows with no CustomerID (24.8% of rows, 15% of revenue) | It's real revenue, even though the customer is unknown |
| **Customer KPIs use known customers only** | KPIs 2 and 4 exclude rows with no CustomerID | We can't track a customer we can't identify |
| **Non-product lines** | Postage, fees, manual adjustments, discounts, and vouchers (`is_product = false`) count in revenue and AOV, but not in Top Products | They're part of what was billed, but they aren't products |
| **Rounding** | Money is rounded to 2 decimals before any `> 0` test | Fully cancelled months can sum to float leftovers like 1.4e-13 instead of 0 |
| **Active customer** | Active in month M if their net revenue in M is > 0 (view `customer_monthly`) | A customer whose only order was cancelled shouldn't count as active |
| **Partial month** | `is_partial_month = true` for the last month in the data (Dec 2011). It's kept in every view and greyed out on the dashboard | Not comparable with full months. It's the last month of the extract, not "last invoice before month end": Dec 2010 ends Dec 23 (Christmas shutdown) but is complete |
| **Month** | The calendar month of `invoice_ts`. No invoice spans two months | So monthly counts can be added up |
| **Refresh frequency / latency** | **Now:** on demand. The dataset is static (it ends 9 Dec 2011), so numbers change only when `python pipeline.py` is rerun (~13 s) and `retail.duckdb` is committed (README → "How to refresh"). The dashboard always shows the last committed build. **In production:** a daily overnight batch, so every KPI is at most about 1 day old | No new data arrives, so a schedule would only rebuild identical numbers |

Data cleaning rules (duplicates, "A" invoices, price ≤ 0, StockCode case) are in `docs/data_quality.md`.

---

## KPI 1: Monthly net revenue
- **View:** `kpi_monthly_revenue`, one row per month
- **Question:** how much money did we make each month, after cancellations?
- **Definition:** `net_revenue = round(sum(line_revenue), 2)`. Also shows `gross_sales` (non-cancelled lines) and `cancellations` (negative), so `gross_sales + cancellations = net_revenue`.
- **Includes:** all rows: no-customer rows, non-product lines, cancellations.
- **Sanity values:** total net revenue £9,737,069.01 (gross £10,631,048.74, cancellations −£893,979.73). The peak is Nov 2011 at £1,456,145.80. Dec 2011 (partial) is £432,701.06.
- **Refresh / latency:** on demand now (static data). In production, a daily batch, so it's at most about 1 day old. The current month is partial until it closes, just like Dec 2011. Closed months don't move when a late cancellation arrives, because cancellations count in the month they happen.
- **Caveats:**
  - Some cancellations may be for orders placed before Dec 2010. Their original sale isn't in the data, so the earliest months could be slightly understated.
  - Jan 2011 and Dec 2011 have large cancellations (−£131k and −£205k), mostly from the two cancelled bulk orders.
  - Cancellations count in the month they happen, not the month of the original sale, because nothing links a "C" invoice back to its original invoice. So some money shifts between months.

## KPI 2: Monthly customer retention
- **View:** `kpi_monthly_retention`, one row per month M, from Jan 2011
- **Question:** of the customers who bought last month, what share bought again this month?
- **Definition:** `retention_rate = customers_retained / customers_prev_month`, where:
  - `customers_prev_month` = customers active in M−1
  - `customers_retained` = those of them also active in M
- **Month matching:** M−1 is found by calendar (`invoice_month + 1 month`), not "previous row" or `LAG()`. A customer active in March and May is **not** counted as retained in May.
- **Includes:** known customers only, using the active rule (net revenue > 0).
- **Sanity values:** full months range from 30.8% (Apr 2011) to 45.5% (Nov 2011). Feb 2011 is 35.05% (258 of 736), which matches an independent check in pandas. Dec 2011 shows 22.2% because it's partial.
- **Refresh / latency:** on demand now (static data). In production, a daily batch, but month M's rate is only final once month M has closed. Until then customers have had less time to buy again, so the rate reads low (the Dec 2011 effect), and the current month should stay flagged as partial.
- **Caveats:**
  - This is strict month-over-month retention. Many customers are wholesalers who order every few months, so a customer ordering every 2 months shows as "not retained" every other month. A cohort view (still buying N months after first purchase) would show stickier behaviour; it's a possible next step.
  - The Dec 2010 base includes long-standing customers whose history before the data starts is unknown.
  - The share of revenue with no CustomerID varies by month (8.7% in Sep 2011 to 26% in Dec 2010), so retention covers a different slice of the business each month.
  - A customer who buys something new but returns more in the same month nets ≤ 0 and counts as inactive (79 customer-months, 78 customers). See decision #13.

## KPI 3: Average order value (AOV)
- **View:** `kpi_monthly_aov`, one row per month
- **Question:** how much is a typical order worth, after cancellations?
- **Definition:** `aov = net revenue / count(DISTINCT non-cancelled invoice_no)`
  - **Numerator:** the same net revenue as KPI 1, so `aov = KPI 1 net_revenue / orders` and the two KPIs can be checked against each other.
  - **Overall AOV:** `sum(net_revenue) / sum(orders)`, which works because no invoice spans two months.
- **Includes:** all non-cancelled invoices, including the 7% with no CustomerID and the 186 that contain only non-product lines (92 manual "M" invoices, 76 postage-only, 2 Amazon fees; about 1% of orders and revenue).
- **Sanity values:** overall AOV is £487.85 over 19,959 orders. Monthly AOV ranges from £395.16 (Apr 2011) to £553.94 (Sep 2011).
- **Refresh / latency:** on demand now (static data). In production, a daily batch, so it's at most about 1 day old. The current month's AOV is based on fewer orders until the month closes, so it moves more from day to day.
- **Caveats:**
  - The numerator nets off cancellations that may belong to orders from an earlier month.
  - Wholesale and retail orders are mixed together, so the mean sits well above a "typical" small order.

## KPI 4: Observed revenue per customer (CLV proxy)
- **View:** `kpi_customer_revenue`, one row per known customer
- **Question:** how much has each customer been worth so far?
- **Definition:** `net_revenue` per customer over the whole data window, plus `orders`, `active_months`, `first_purchase_month`, and `country` (the customer's most frequent country).
- **Includes:** all 4,371 known customers, including 54 whose total net revenue is ≤ 0 and 44 who never had a positive month (`first_purchase_month` is NULL). Keeping them makes the view add back up to known-customer revenue.
- **Sanity values:** **mean £1,893.96, median £644.24.** The top customer (14646) is worth £279,489.02. Customers average 4.24 orders across 2.97 active months.
- **Refresh / latency:** on demand now (static data). In production, a daily batch. This is a running total per customer, so it changes with every batch, and newer customers' numbers grow fastest as their history fills in.
- **This is not true CLV:**
  - It uses revenue, not margin.
  - There's no churn or forecast model.
  - It's right-censored: someone who joined in Nov 2011 has had 1 month to spend, against 13 for a Dec 2010 customer.
  - Always show the median next to the mean, because a few large wholesale accounts pull the mean up.
- **Caveat:** 15% of revenue has no CustomerID and isn't in this view. That share varies by month (8.7%–26%), so per-customer figures for different periods cover different slices of revenue.

## KPI 5: Top products by net revenue
- **View:** `kpi_top_products`, one row per product, all products ranked
- **Question:** which products bring in the most money after cancellations?
- **Definition:** `net_revenue = sum(line_revenue)` per `stock_code`, product lines only. The description comes from `dim_product` (the most frequent description per code). It also shows `net_quantity`, `orders`, and `revenue_rank`.
- **Excludes:** non-product codes (POST, DOT, M, D, fees, vouchers, …).
- **Sanity values:** #1 is REGENCY CAKESTAND 3 TIER at £164,459.49, and #2 is WHITE HANGING HEART T-LIGHT HOLDER at £99,790.93. Under gross revenue, PAPER CRAFT, LITTLE BIRDIE would rank #2 (£168k), but its single bulk order was cancelled, so its net revenue is £0.
- **Refresh / latency:** on demand now (static data). In production, a daily batch, so it's at most about 1 day old. Rankings can change from day to day, and a big order can jump to the top and drop out again if it's cancelled, as PAPER CRAFT's was.
- **Caveats:**
  - 19 products have negative net revenue, most likely cancellations of sales made before the data starts.
  - Ranking `85123A` correctly depends on the StockCode uppercase rule.

---

## How the KPIs are checked

`pipeline.py` stops with an error if any of these fail:
- `kpi_monthly_revenue` adds up to the `fact_sales` total (within £1, because each row is rounded).
- `kpi_customer_revenue` adds up to known-customer revenue in `fact_sales`.
- `kpi_top_products` adds up to product-line revenue in `fact_sales`.
- `dim_customer.first_purchase_month` matches the first active month in `customer_monthly`. The active rule is written twice, so this keeps the two copies in sync.

The actual rounding drift is under 1p for all three revenue views.
