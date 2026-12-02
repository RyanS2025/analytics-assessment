# AI Usage Log

I used Claude Code to draft code and docs. Below is what it produced
and what I verified, changed, or caught myself.

## Block 1: Explore + cleaning pipeline
- **Claude:** profiled the data, proposed cleaning rules, drafted pipeline.py
- **Me:**
  - Verified counts independently with scratch.py; found an off-by-2 in price <= 0, caused by the "A" rows being dropped first
  - Hit the Description mixed-type error myself and told Claude to read it as string
  - Added to Claude's plan: revenue reconciliation (not just rows), CustomerID as nullable int, InvoiceDate as datetime
  - Looked at extreme quantities and found the cancelled bulk orders; defined active customer as net revenue > 0

## Block 2: Warehouse tables
- **Claude:** found StockCodes differing only by case, proposed uppercasing
- **Me:** verified 85123A/85123a are the same product before approving; also found junk descriptions ("?", "wrongly marked carton") under the same code

## Block 3: KPI views
- **Claude:** wrote the 6 views, metrics docs, and 4 new checks
- **Me:** independently recomputed Feb 2011 retention in pandas (258/736 = 35.05%); matched the view exactly

## Docs
- **Claude:** drafted decisions.md
- **Me:** caught 3 wrong numbers (wrong month, rows% vs revenue%, rule-order count) by checking against pipeline output; fixed using logged counts