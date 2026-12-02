# My independent hand check: raw row count, missing CustomerID, cancellations, duplicates, and price <= 0, to compare with pipeline.py's log.
# Run from the repo root (paths are relative to it): python scripts/verify_counts.py   (needs data/raw/Online Retail.xlsx)
import os
import pandas as pd

pd.set_option("display.max_columns", None)

# load once from excel, then cache to parquet so reruns are fast
if os.path.exists("data/raw/retail.parquet"):
    df = pd.read_parquet("data/raw/retail.parquet")
else:
    df = pd.read_excel(
        "data/raw/Online Retail.xlsx",
        dtype={"InvoiceNo": str, "StockCode": str, "Description": str},
    )
    df.to_parquet("data/raw/retail.parquet")

print("total rows:", len(df))
print("missing customer:", df["CustomerID"].isna().sum())
print("cancellations:", df["InvoiceNo"].str.startswith("C").sum())
print("duplicates:", df.duplicated().sum())
print("price <= 0:", (df["UnitPrice"] <= 0).sum())
