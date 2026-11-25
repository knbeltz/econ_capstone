"""Download IMF monthly Treasury bill and government bond yields for 11 EMEs, 2000–2019."""

import argparse
import csv
import json
import re
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = "https://api.imf.org/external/sdmx/3.0"
DATAFLOW = "IMF.STA/MFS_IR/+"
INDICATORS = {
    "GSTBILY_RT_PT_A_PT": "Government securities: Treasury bills yields, percent per annum",
    "S13BOND_RT_PT_A_PT": "Government bond yield, percent per annum",
}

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
MONTHS = [
    f"{year}-{month:02d}"
    for year in range(2000, 2020)
    for month in range(1, 13)
]


def fetch_series(country, indicator):
    """Fetch one series so a country with no data can be reported separately."""
    key = f"{country}.{indicator}.M"
    query = urlencode({
        "c[TIME_PERIOD]": f"ge:{MONTHS[0]}+le:{MONTHS[-1]}",
        "format": "jsondata",
    })
    url = f"{BASE_URL}/data/dataflow/{DATAFLOW}/{key}?{query}"
    request = Request(url, headers={
        "User-Agent": "capstone-imf-monthly/1.0",
    })

    for attempt in range(5):
        try:
            with urlopen(request, timeout=90) as response:
                if response.status == 204:
                    return {}, {"url": url, "http_status": 204, "response": ""}
                raw = response.read().decode("utf-8-sig")
                return parse_series(raw, key), {
                    "url": url, "http_status": response.status, "response": raw,
                }
        except HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            if exc.code == 404 and ("no records found" in raw.lower()
                                    or "no data found" in raw.lower()):
                return {}, {"url": url, "http_status": exc.code, "response": raw}
            if exc.code != 429 and exc.code < 500:
                raise RuntimeError(f"HTTP {exc.code} for {url}: {raw[:400]}") from exc
            last_error = exc
            detail = raw[:400]
        except (URLError, TimeoutError) as exc:
            last_error = exc
            detail = ""

        if attempt < 4:
            time.sleep(2 ** attempt)

    raise RuntimeError(f"Download failed for {url}: {last_error} {detail}".rstrip()) from last_error


def parse_month(period):
    """Normalize monthly SDMX codes and ISO timestamps to YYYY-MM."""
    for field in ("id", "value", "name", "start"):
        raw = period.get(field)
        if isinstance(raw, str):
            match = re.fullmatch(
                r"(\d{4})-M?(0[1-9]|1[0-2])(?:-\d{2}(?:T.*)?)?", raw.strip()
            )
            if match:
                return "-".join(match.groups())
    raise ValueError(f"Unrecognized IMF monthly time period: {period!r}")


def parse_series(raw, key):
    """Read the SDMX JSON series and decode observation indexes."""
    payload = json.loads(raw)
    data = payload.get("data", payload)
    structures = data.get("structures")
    structure = structures[0] if structures else data["structure"]
    dimensions = structure["dimensions"]
    expected = dict(zip(("COUNTRY", "INDICATOR", "FREQUENCY"), key.split(".")))
    series_dimensions = dimensions["series"]
    observation_dimensions = dimensions["observation"]
    if len(observation_dimensions) != 1 or observation_dimensions[0]["id"] != "TIME_PERIOD":
        raise ValueError(f"Unexpected observation dimensions for {key}")
    periods = observation_dimensions[0]["values"]

    values = {}
    for dataset in data["dataSets"]:
        for indexes, series in dataset.get("series", {}).items():
            actual = {
                dim["id"]: dim["values"][int(index)]["id"]
                for dim, index in zip(series_dimensions, indexes.split(":"), strict=True)
            }
            if any(actual.get(name) != code for name, code in expected.items()):
                raise ValueError(f"Unexpected series for {key}: {actual}")

            for index, observation in series["observations"].items():
                month = parse_month(periods[int(index)])
                if month not in MONTHS:
                    continue
                if month in values:
                    raise ValueError(f"Duplicate month for {key}: {month}")
                value = observation[0]
                if value is None or value in ("", "."):
                    values[month] = None
                    continue
                try:
                    if not Decimal(str(value)).is_finite():
                        raise InvalidOperation
                except InvalidOperation as exc:
                    raise ValueError(f"Invalid yield for {key} in {month}: {value!r}") from exc
                values[month] = value

    return values


def write_csv(path, rows):
    """Write dictionaries using the first row's column order."""
    with path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    default_output_dir = Path(__file__).resolve().parent / "data_output" / "imf_output"
    parser.add_argument("--output-dir", type=Path, default=default_output_dir)
    output_dir = parser.parse_args().output_dir

    panel = []
    coverage = []
    raw_responses = {}

    for country, name in COUNTRIES.items():
        series_by_indicator = {}
        raw_responses[country] = {}
        for indicator in INDICATORS:
            values, response = fetch_series(country, indicator)
            series_by_indicator[indicator] = values
            raw_responses[country][indicator] = response

            present = [month for month in MONTHS if values.get(month) is not None]
            missing = [month for month in MONTHS if values.get(month) is None]
            coverage.append({
                "country_code": country,
                "country": name,
                "indicator": indicator,
                "expected_months": len(MONTHS),
                "available_months": len(present),
                "missing_months": len(missing),
                "first_available": present[0] if present else "",
                "last_available": present[-1] if present else "",
                "missing_periods": " ".join(missing),
            })
            print(f"{country} {indicator}: {len(present)}/{len(MONTHS)} months available")

        for month in MONTHS:
            panel.append({
                "country_code": country,
                "country": name,
                "month": month,
                **{indicator: values.get(month)
                   for indicator, values in series_by_indicator.items()},
            })

    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(output_dir / "imf_yields_monthly_2000_2019.csv", panel)
    write_csv(output_dir / "coverage.csv", coverage)
    provenance = {
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataflow": DATAFLOW,
        "indicators": INDICATORS,
        "raw_api_responses": raw_responses,
    }
    (output_dir / "metadata_and_raw.json").write_text(
        json.dumps(provenance, indent=2, ensure_ascii=False), encoding="utf-8",
    )
    print(f"Saved {len(panel):,} country-month rows to {output_dir.resolve()}")


if __name__ == "__main__":
    main()
