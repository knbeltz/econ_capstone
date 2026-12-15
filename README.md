# U.S. monetary policy and emerging markets

How do emerging economies respond to a U.S. monetary policy shock? This economics capstone uses monthly vector autoregressions (VARs) to compare impulse responses across two periods. The analysis pairs macroeconomic data with either sovereign bond spreads or long-term government bond yields.

## Start with the data

The repository includes a [monthly panel](data/data_output/monthly_panel.csv) with 2,640 unique country-month observations from January 2000 through December 2019. It covers Brazil, Chile, Colombia, Mexico, Malaysia, Peru, the Philippines, Poland, Thailand, Turkey, and South Africa. Individual series have different coverage.

To see observation counts and descriptive statistics, run these commands from the repository root. The summary script uses only the Python standard library.

```sh
python3 summarize_monthly_panel.py
```

## Choose an analysis

| Period | Sovereign spreads | Long-term yields | Alternative shock measures |
| --- | --- | --- | --- |
| 2001–2006 | [EMBI VAR](2001-2006/2001-2006_EMBI_VAR.ipynb) | [Long-term VAR](2001-2006/LongTerm_VAR_2001-2006.ipynb) | [ED4 and FF1](2001-2006/Robustness%20Checks/) |
| 2009–2015 | [EMBI VAR](2009-2015/2009-2015_EMBI_VAR.ipynb) | [Long-term VAR](2009-2015/LongTerm_VAR_2009-2015.ipynb) | [ED4 and FF1, including 5 and 25 basis point FF1 variants](2009-2015/Robustness%20Checks/) |

The period labels group the notebooks. Check the dates in each notebook and its `results/samples.csv` for the actual estimation window. For example, the [later sample report](2009-2015/results/samples.csv) lists January 2009 through December 2014 for South Africa. The other reports describe data coverage, Augmented Dickey–Fuller test results, and sample availability after transformation.

The [currency analysis](currency_deviation_analysis.ipynb) plots percentage deviations of real exchange rates against the U.S. dollar from their trends. It saves the chart to `results/real_fx_deviation_from_trend.png`.

## Run the notebooks

The local environment uses Python 3.14. To create a fresh environment on macOS or Linux, run the following from the repository root.

```sh
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
jupyter lab
```

1. Open a notebook and select the virtual environment's kernel.
2. Check `DATA` in the setup cell. Several VAR notebooks use an absolute path from the original machine. Replace it with the full path to your local `data/data_output/monthly_panel.csv`.
3. Check `OUT` before running all cells in order. Notebooks in the same directory can overwrite each other's reports. Use separate output folders to keep results for comparison.

## Rebuild the panel

The [aggregation script](data/data_aggregation.py) reads prepared World Bank GEM, FRED, BCRP, and IMF files under `data/data_output/` and the Monetary Events sheet of [the shock workbook](data/FF4_shocks_data.xlsx). Run this only when you want to regenerate the tracked CSV.

```sh
.venv/bin/python -B data/data_aggregation.py
```

GEM defines the country-month grid. U.S. series join by month. Blank cells indicate unavailable values. For FF1 and FF4, months without events have a zero sum. If an event lacks a value, the monthly sum for that series stays blank. Monthly changes require consecutive months.

EMBIG spreads are in basis points, IMF yields are in percent per year, and monetary shock changes are in percentage points. Log columns use natural logs of positive, finite levels.
