import argparse
import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = "https://api.worldbank.org/v2"
SOURCE = "15"  # World Bank Global Economic Monitor

COUNTRIES = {
    "BRA": "Brazil",
    "MEX": "Mexico",
    "CHL": "Chile",
    "COL": "Colombia",
    "PER": "Peru",
    "ZAF": "South Africa",
    "TUR": "Turkey",
    "POL": "Poland",
    "MYS": "Malaysia",
    "PHL": "Philippines",
    "THA": "Thailand",
}

INDICATORS = ("DPANUSSPB", "IPTOTSAKD", "CPTOTSAXN")  # Exchange rate, industrial production, and CPI
US_CPI_INDICATOR = "CPTOTNSXN"  # U.S. headline CPI index, unadjusted

# Build all 240 month labels in the API's format, from 2000M01 to 2019M12.
MONTHS = [
    f"{year}M{month:02d}"
    for year in range(2000, 2020)
    for month in range(1, 13)
]


def fetch_json(url):
    """Download and parse one JSON response, retrying temporary request failures."""
    max_attempts = 5

    for attempt in range(max_attempts):
        try:
            request = Request(
                url,
                headers={"User-Agent": "GEM-monthly-download/1.0"},
            )
            with urlopen(request, timeout=90) as response:
                return json.load(response)

        except (HTTPError, URLError, TimeoutError) as exc:
            # Retry HTTP 429 (rate limiting) and server errors such as 503.
            if isinstance(exc, HTTPError):
                retryable_status = exc.code == 429 or exc.code >= 500
                if not retryable_status:
                    raise

            if attempt == max_attempts - 1:
                raise RuntimeError(f"Download failed: {url}") from exc

            # Wait 1, 2, 4, then 8 seconds between attempts.
            time.sleep(2 ** attempt)

def fetch_pages(path, params):
    """Collect all records and save each API response with its URL."""
    records = []
    responses = []
    page = 1

    while True:
        query = dict(params, format="json", per_page=10000, page=page)
        url = f"{BASE_URL}/{path}?{urlencode(query)}"
        payload = fetch_json(url)

        # Expect a two-item list with pagination information first.
        if (
            not isinstance(payload, list)
            or len(payload) != 2
            or not isinstance(payload[0], dict)
            or "message" in payload[0]
        ):
            raise RuntimeError(f"Unexpected World Bank response: {payload!r}")

        page_info, page_records = payload

        # Keep the full response for later reference and collect individual records.
        responses.append({"url": url, "response": payload})
        records.extend(page_records or [])

        if page >= int(page_info["pages"]):
            return records, responses

        page += 1

def write_csv(path, columns, rows):
    """Write row dictionaries to a CSV in the specified column order."""
    # Write mode replaces an existing file. Let the CSV writer manage line endings.
    with path.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)

def main():
    default_output_dir = (
        Path(__file__).resolve().parent / "data_output" / "gem_output"
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=default_output_dir)
    args = parser.parse_args()

    output_dir = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    # Check that each indicator has one metadata entry from GEM.
    metadata = {}
    for indicator in (*INDICATORS, US_CPI_INDICATOR):
        items, _ = fetch_pages(f"indicator/{indicator}", {"source": SOURCE})

        if len(items) != 1 or str(items[0]["source"]["id"]) != SOURCE:
            raise RuntimeError(f"Could not identify GEM metadata for {indicator}")

        metadata[indicator] = items[0]

    date_range = {"source": SOURCE, "date": "2000M01:2019M12"}
    country_codes = ";".join(COUNTRIES)
    indicator_codes = ";".join(INDICATORS)

    records, raw_responses = fetch_pages(
        f"country/{country_codes}/indicator/{indicator_codes}",
        date_range,
    )

    # A country and month can have two values, so include the indicator in the key.
    values = {}
    for record in records:
        country = record.get("countryiso3code") or record["country"]["id"]
        indicator = record["indicator"]["id"]
        period = record["date"]

        if (
            country not in COUNTRIES
            or indicator not in INDICATORS
            or period not in MONTHS
        ):
            raise RuntimeError(f"Unexpected country, indicator, or month: {record!r}")

        key = (country, period, indicator)
        if key in values:
            raise RuntimeError(f"Duplicate observation: {key}")

        values[key] = record["value"]

    panel = []
    coverage = []

    for country, name in COUNTRIES.items():
        # Keep all calendar months. A missing lookup becomes a blank CSV cell.
        for period in MONTHS:
            row = {
                "country_code": country,
                "country": name,
                "month": period.replace("M", "-"),
            }
            for indicator in INDICATORS:
                row[indicator] = values.get((country, period, indicator))
            panel.append(row)

        # Count coverage separately for each indicator within this country.
        for indicator in INDICATORS:
            present = [
                period
                for period in MONTHS
                if values.get((country, period, indicator)) is not None
            ]
            coverage.append({
                "country_code": country,
                "country": name,
                "indicator": indicator,
                "expected_months": len(MONTHS),
                "available_months": len(present),
                "missing_months": len(MONTHS) - len(present),
                "first_available": present[0].replace("M", "-") if present else "",
                "last_available": present[-1].replace("M", "-") if present else "",
            })

    cpi_records, cpi_responses = fetch_pages(
        f"country/USA/indicator/{US_CPI_INDICATOR}",
        date_range,
    )
    raw_responses.extend(cpi_responses)

    # Month alone identifies a value in this single-country, single-indicator request.
    cpi_values = {}
    for record in cpi_records:
        country = record.get("countryiso3code") or record["country"]["id"]
        indicator = record["indicator"]["id"]
        period = record["date"]

        if country != "USA" or indicator != US_CPI_INDICATOR or period not in MONTHS:
            raise RuntimeError(f"Unexpected US CPI observation: {record!r}")

        if period in cpi_values:
            raise RuntimeError(f"Duplicate US CPI observation: {period}")

        cpi_values[period] = record["value"]

    cpi_panel = [
        {
            "country_code": "USA",
            "country": "United States",
            "month": period.replace("M", "-"),
            US_CPI_INDICATOR: cpi_values.get(period),
        }
        for period in MONTHS
    ]

    present = [period for period in MONTHS if cpi_values.get(period) is not None]
    coverage.append({
        "country_code": "USA",
        "country": "United States",
        "indicator": US_CPI_INDICATOR,
        "expected_months": len(MONTHS),
        "available_months": len(present),
        "missing_months": len(MONTHS) - len(present),
        "first_available": present[0].replace("M", "-") if present else "",
        "last_available": present[-1].replace("M", "-") if present else "",
    })

    write_csv(
        output_dir / "usa_cpi_monthly_2000_2019.csv",
        ["country_code", "country", "month", US_CPI_INDICATOR],
        cpi_panel,
    )
    write_csv(
        output_dir / "gem_monthly_2000_2019.csv",
        ["country_code", "country", "month", *INDICATORS],
        panel,
    )
    write_csv(output_dir / "coverage.csv", list(coverage[0]), coverage)

    provenance = {
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_id": SOURCE,
        "indicators": metadata,
        "raw_api_responses": raw_responses,
    }
    (output_dir / "metadata_and_raw.json").write_text(
        json.dumps(provenance, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print(f"Saved {len(panel):,} country-month rows to {output_dir.resolve()}")
    print(f"Saved {len(cpi_panel)} United States monthly CPI rows")
    for row in coverage:
        print(
            f"{row['country_code']} {row['indicator']}: "
            f"{row['available_months']}/{row['expected_months']} available, "
            f"{row['missing_months']} missing"
        )


if __name__ == "__main__":
    main()