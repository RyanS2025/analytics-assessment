# Data quality log

Raw: 541,909 rows, £9,747,747.93. Clean: 534,128 rows, £9,737,069.01 net revenue.
Row and revenue counts come from `pipeline.py` output. Drops are counted in order (duplicates → "A" invoices → price), so no row is counted twice.

| Issue | Rows affected | Rule applied | Rationale |
|-------|---------------|--------------|-----------|
| Exact duplicate rows | 5,268 (£21,740.98) | Drop, keep first copy | The same line was recorded twice and would be double-counted |
| "A" adjustment invoices | 3 (net −£11,062.06) | Drop | Bad-debt adjustments, not sales. The price rule alone would keep only the +£11,062.06 row |
| UnitPrice ≤ 0 | 2,510 (£0.00) | Drop | Free items and stock write-offs. Includes all 1,336 negative-quantity rows that aren't cancellations |
| Cancellations ("C" invoices) | 9,251 (−£893,979.73) | Keep, `is_cancellation = True` | Revenue is net of cancellations |
| Non-product StockCodes | 2,923 (−£34,249.15) | Keep, `is_product = False` | Postage, fees, adjustments, and vouchers count in revenue but not in Top Products. `DCGS*` codes are treated as products |
| Missing CustomerID | 132,564 (24.8%, £1,458,549.59) | Keep | Real revenue. Excluded from retention and per-customer KPIs |
| Mixed types (Description, IDs) | All rows | Read as string on load | Numeric cells in Description crashed the parquet write |
| CustomerID loads as float | 401,564 non-null | Cast to nullable `Int64` | 17850.0 → 17850. The cast raises an error if any ID isn't a whole number |
| StockCode case variants (`85123a` vs `85123A`) | 1,974 rows, 117 codes (£31,388) | Uppercase, after the drop rules | Same product and description. Without this, Top Products splits one item across two codes. 2 rows became exact duplicates afterwards; they're kept, since a double-log can't be proven |
| StockCode has several descriptions | 215 codes, after merging case variants (e.g. "DOILY" / "DOILEY", "?") | `dim_product` uses the most frequent; ties (4) broken alphabetically | Spelling variants and junk notes; the most frequent is the real product name |
| Customer has several countries | 8 customers | `dim_customer` uses the most frequent; ties broken alphabetically | `fact_sales.country` keeps the per-sale country for country-level revenue |
| Net revenue lands just above 0 (e.g. 1.4e-13) | 10 customer-months | Round to 2 decimals before `> 0` tests | Float leftovers from a fully cancelled month would otherwise count as a purchase |
| Dec 2011 is partial (ends 2011-12-09 12:50) | None changed | Flag in charts and docs | Not comparable to full months |
| Cancellations of pre-Dec-2010 orders | Unknown | None (documented) | The original sale isn't in the data, so the earliest months' net revenue is slightly understated |
