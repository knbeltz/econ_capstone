# BCRP EMBIG monthly averages, 2000–2019

The primary CSV contains arithmetic means of available daily EMBIG spread
levels in basis points. The six covered countries each have 240 months.
The other six country columns are blank because no matching BCRP series was
found for them. Each covered country uses one historical series throughout.
Missing daily values are omitted without forward filling or interpolation.

Daily catalog: https://estadisticas.bcrp.gob.pe/estadisticas/series/diarias/tasas-de-interes-internacionales
Attribution: Reuters, JPMorgan.

Use daily_metadata.json for series codes and the source URL, raw_daily/ for
the original response, daily_observations.csv for the daily levels, and
monthly_daily_aggregation.csv for the averages and daily observation counts.

When source_observations.csv is available, published_vs_daily_monthly.csv
compares these averages with BCRP's published monthly observations. The
difference is the daily mean minus the published monthly spread. Differences
may reflect revisions or averaging conventions.

The script preserves a pre-existing primary CSV as
embig_published_monthly_only_2000_2019.csv if that backup does not already
exist. The older download_bcrp_embig.py writes its monthly-only extraction to
the same primary filename. Run this script afterward to restore the derived panel.
