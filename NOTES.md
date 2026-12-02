# Notes

Running log of decisions and assumptions, one section per block.

## Block 0: Repo skeleton + environment
- Local env is Python 3.14.0 in `.venv`. Streamlit Cloud must be set to a matching Python version at deploy time.
- `requirements.txt` pins only the 6 top-level packages to the versions tested locally (`==`). I didn't commit a full `pip freeze` because it's noisy and harder to read.
- pandas is 3.x, where Copy-on-Write and the new string dtype are the defaults. Cleaning code should avoid chained assignment (`df[col][mask] = ...`).
- `.gitignore` excludes `data/raw/` (46 MB of re-downloadable source), `.venv/`, `__pycache__/`, `.DS_Store`, and `.remember/` (local Claude Code plugin state).
- `retail.duckdb` and the cleaned parquet are deliberately not ignored yet. The deployed dashboard needs data in the repo, so this gets decided in the deploy block.
