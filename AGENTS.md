# Repository guide

## Project layout

- `VAR_code.ipynb` contains the main VAR analysis. `Robustness_Checks/` contains alternative specifications and their tracked results.
- `data/worldbank.py`, `data/fred.py`, `data/peru_cb.py`, and `data/imf.py` prepare source data. The prepared inputs live under `data/data_output/`, and the monetary event workbook is `data/FF4_shocks_data.xlsx`.
- `data/data_aggregation.py` builds the tracked `data/data_output/monthly_panel.csv` from local inputs.

## Data and analysis

- The GEM data define the baseline sample of 11 countries from January 2000 through December 2019. Preserve one row per `country_code` and `month` unless the task explicitly changes the sample.
- Join country-level data on validated country-month keys and U.S. series on month. Leave unavailable source values blank unless the series has an explicit rule for missing observations.
- FF1 and FF4 use the workbook's `Monetary Events` sheet and share the same monthly aggregation. A month with no events has a zero sum. A month with an event missing a value has a blank sum for that series. Month-over-month changes use consecutive calendar months.
- Keep levels and derived columns available to notebook consumers. The panel uses natural logs of positive, finite levels. EMBIG spreads are in basis points, IMF yields are in percent per annum, and monetary shock changes are in percentage points.
- Apply analysis-specific country exclusions or transformations in the relevant notebook so the shared panel remains reusable.

## Verification

- Use the repository's `.venv` when available. Dependencies are listed in `requirements.txt`.
- From the repository root, run `.venv/bin/python -B data/data_aggregation.py` when an aggregation change should update the tracked CSV. The baseline build writes 2,640 rows. Check country-month uniqueness, compare new values with the applicable source, and inspect the CSV diff before committing.
- For notebook changes, run the affected analysis with the intended input and sample when possible. Check data and output paths after moving a notebook.
- Keep local credentials, virtual environments, and temporary Excel lock files out of commits. Inspect `git status --short` before staging.
