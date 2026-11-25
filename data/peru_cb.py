"""Download daily BCRP EMBIG spreads and average them by month for 2000–2019.

Run with python3 download_bcrp_daily_monthly.py. Uses the standard library.
Outputs are written next to the script under test_data_output/bcrp_output.
"""

import csv
import datetime as dt
import json
import time
import urllib.request
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

BASE = "https://estadisticas.bcrp.gob.pe/estadisticas/series"
START_YEAR = 2000
END_YEAR = 2019
PERIOD = f"{START_YEAR}_{END_YEAR}"
OUTPUT_DIR = Path(__file__).resolve().parent / "data_output" / "bcrp_output"

# English output name: (Spanish API label, historical daily series code).
SERIES = {
    "Brazil": ("Brasil", "PD04711XD"),
    "Mexico": ("México", "PD04713XD"),
    "Chile": ("Chile", "PD38581XD"),
    "Colombia": ("Colombia", "PD04715XD"),
    "Peru": ("Perú", "PD04709XD"),
}
COUNTRIES = [
    *SERIES, "South Africa", "Turkey", "Poland", "Malaysia", "Philippines", "Thailand",
]
MONTH_NUMBERS = dict(
    zip("Ene Feb Mar Abr May Jun Jul Ago Sep Oct Nov Dic".split(), range(1, 13))
)
MONTH_NUMBERS["Set"] = 9
MISSING_VALUES = {"", "n.d.", "n.d", "nd", "s/i", "-"}

README = """# BCRP EMBIG monthly averages, 2000–2019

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
"""


def build_url():
    codes = "-".join(code for _, code in SERIES.values())
    return f"{BASE}/api/{codes}/json/{START_YEAR}-1-1/{END_YEAR}-12-31/esp"


def fetch_json(url):
    """Read BCRP's JSON response, retrying failed requests twice."""
    request = urllib.request.Request(
        url, headers={"User-Agent": "BCRP-academic-data-download/1.0"}
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                return json.loads(response.read().decode("utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def write_csv(path, columns, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def match_response_series(response_series):
    """Map countries to metadata in the order returned by BCRP."""
    by_country = {}
    for series in response_series:
        name = series["name"]
        matches = [
            country for country, (label, _) in SERIES.items()
            if f"EMBIG {label} (pbs)" in name
        ]
        if len(matches) != 1 or matches[0] in by_country:
            raise ValueError(f"Unexpected or duplicate BCRP series: {name}")
        by_country[matches[0]] = series

    missing = SERIES.keys() - by_country.keys()
    if missing:
        raise ValueError(f"BCRP response is missing series for {', '.join(sorted(missing))}")
    return by_country


def parse_daily_observations(periods, countries):
    """Collect daily CSV rows and numeric levels grouped by country and month."""
    daily_rows = []
    levels_by_month = defaultdict(list)
    seen_dates = set()

    for period in periods:
        day, month, year = period["name"].split(".")
        # The request covers 2000–2019, so two-digit years belong to the 2000s.
        full_year = 2000 + int(year) if len(year) == 2 else int(year)
        date = dt.date(full_year, MONTH_NUMBERS[month], int(day))
        if not START_YEAR <= date.year <= END_YEAR:
            continue
        if date in seen_dates:
            raise ValueError(f"Duplicate BCRP observation date: {date}")
        seen_dates.add(date)

        values = period["values"]
        if len(values) != len(countries):
            raise ValueError(f"Unexpected number of values on {date}: {len(values)}")

        date_text = date.isoformat()
        month_key = date_text[:7]
        for country, raw_value in zip(countries, values):
            value = raw_value.strip()
            if value.lower() in MISSING_VALUES:
                continue
            spread = Decimal(value)
            if not spread.is_finite() or spread < 0:
                raise ValueError(f"Invalid spread for {country} on {date}: {value}")

            levels_by_month[country, month_key].append(spread)
            daily_rows.append({
                "date": date_text,
                "country": country,
                "spread_bps": value,
                "series_code": SERIES[country][1],
            })

    return daily_rows, levels_by_month


def calculate_monthly_averages(months, levels_by_month):
    """Require all 240 months for each covered country before publishing."""
    averages = {}
    details = []
    for month in months:
        for country, (_, code) in SERIES.items():
            levels = levels_by_month.get((country, month))
            if not levels:
                raise ValueError(f"Incomplete monthly coverage for {country}: {month}")

            mean = sum(levels) / len(levels)
            averages[country, month] = mean
            details.append({
                "date": month,
                "country": country,
                "spread_bps": format(mean, ".8f"),
                "daily_observations": len(levels),
                "series_code": code,
                "method": "Arithmetic mean of available daily spread levels",
            })
    return averages, details


def write_monthly_panel(path, months, countries, averages):
    rows = []
    for month in months:
        row = {"date": month}
        for country in countries:
            mean = averages.get((country, month))
            row[country] = "" if mean is None else format(mean, ".8f")
        rows.append(row)
    write_csv(path, ["date", *countries], rows)


def write_coverage(path, months):
    rows = []
    for country in COUNTRIES:
        has_series = country in SERIES
        rows.append({
            "country": country,
            "first_month": months[0] if has_series else "",
            "last_month": months[-1] if has_series else "",
            "observations": len(months) if has_series else 0,
            "missing_months": 0 if has_series else len(months),
            "series_code": SERIES[country][1] if has_series else "",
            "method": (
                "Mean of available daily levels" if has_series
                else "No BCRP country EMBIG series found"
            ),
        })
    write_csv(path, list(rows[0]), rows)


def compare_published_monthly(output_dir, averages):
    source = output_dir / "source_observations.csv"
    if not source.exists():
        return []

    comparisons = []
    with source.open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            average = averages[row["country"], row["date"]]
            difference = average - Decimal(row["spread_bps"])
            comparisons.append({
                "date": row["date"],
                "country": row["country"],
                "published_series": row["series_code"],
                "published_bps": row["spread_bps"],
                "daily_mean_bps": format(average, ".8f"),
                "difference_bps": format(difference, ".8f"),
            })

    columns = [
        "date", "country", "published_series", "published_bps",
        "daily_mean_bps", "difference_bps",
    ]
    write_csv(output_dir / "published_vs_daily_monthly.csv", columns, comparisons)
    return comparisons


def main():
    months = [
        f"{year}-{month:02d}"
        for year in range(START_YEAR, END_YEAR + 1)
        for month in range(1, 13)
    ]
    url = build_url()
    data = fetch_json(url)
    retrieved_utc = dt.datetime.now(dt.timezone.utc).isoformat()
    response_series = match_response_series(data["config"]["series"])
    daily_rows, levels_by_month = parse_daily_observations(
        data["periods"], response_series
    )
    averages, details = calculate_monthly_averages(months, levels_by_month)

    raw_dir = OUTPUT_DIR / "raw_daily"
    raw_dir.mkdir(parents=True, exist_ok=True)
    write_json(raw_dir / f"daily_{PERIOD}.json", data)

    primary = OUTPUT_DIR / f"embig_monthly_{PERIOD}.csv"
    backup = OUTPUT_DIR / f"embig_published_monthly_only_{PERIOD}.csv"
    if primary.exists() and not backup.exists():
        backup.write_bytes(primary.read_bytes())

    write_monthly_panel(primary, months, COUNTRIES, averages)
    write_monthly_panel(
        OUTPUT_DIR / f"embig_six_countries_monthly_{PERIOD}.csv",
        months, SERIES, averages,
    )
    write_csv(
        OUTPUT_DIR / "daily_observations.csv",
        ["date", "country", "spread_bps", "series_code"],
        daily_rows,
    )
    write_csv(OUTPUT_DIR / "monthly_daily_aggregation.csv", list(details[0]), details)
    write_coverage(OUTPUT_DIR / "coverage.csv", months)
    comparisons = compare_published_monthly(OUTPUT_DIR, averages)

    write_json(OUTPUT_DIR / "daily_metadata.json", {
        "url": url,
        "retrieved_utc": retrieved_utc,
        "series": response_series,
        "codes": {country: code for country, (_, code) in SERIES.items()},
        "method": (
            "Unweighted arithmetic mean of nonmissing BCRP daily spread levels; "
            "no forward fill; eight decimal places in output."
        ),
    })
    (OUTPUT_DIR / "README.md").write_text(README, encoding="utf-8")

    print(
        f"Created {len(months)} monthly rows; {len(details)} populated "
        f"country-months from {len(daily_rows)} daily observations."
    )
    print(
        "Minimum daily observations per country-month:",
        min(row["daily_observations"] for row in details),
    )
    for version in ("PN011", "PN436"):
        differences = [
            abs(Decimal(row["difference_bps"])) for row in comparisons
            if row["published_series"].startswith(version)
        ]
        mean = float(sum(differences) / len(differences)) if differences else None
        print(version, "comparison count", len(differences), "mean absolute difference", mean)


if __name__ == "__main__":
    main()
