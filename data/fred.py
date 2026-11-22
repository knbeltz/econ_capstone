"""Download published monthly FRED observations and report data coverage."""

import argparse
import calendar
import csv
import json
import os
import re
import tempfile
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen


# This script lives in data_verification, one folder below the project root.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = PROJECT_ROOT / ".env"
FRED_KEY_PATTERN = re.compile(r"[a-z0-9]{32}")

BASE_URL = "https://api.stlouisfed.org/fred"

# The dictionary keys are the FRED series IDs and the output CSV column names.
SERIES = {
    "FEDFUNDS": "Effective federal funds rate",
    "PCE": "Nominal personal consumption expenditures",
    "PCEC96": "Real personal consumption expenditures",
    "INDPRO": "Industrial production: total index",
    "CPIAUCSL": "U.S. headline CPI (all items, CPI-U, seasonally adjusted)",
}


def get_fred_api_key(env_file=ENV_FILE):
    """Read the key from the environment or the project's .env file."""
    # An environment variable takes priority over the .env file.
    if "FRED_API_KEY" in os.environ:
        return os.environ["FRED_API_KEY"].strip() or None

    path = Path(env_file)
    if not path.exists():
        return None

    # Read .env as plain text. If the key appears twice, use the last entry.
    value = None
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\s*(?:export\s+)?FRED_API_KEY\s*=\s*(.*?)\s*$", line)
        if match:
            candidate = match[1]  # The text after the equals sign.
            if (
                len(candidate) >= 2
                and candidate[0] == candidate[-1]
                and candidate[0] in "\"'"
            ):
                candidate = candidate[1:-1]  # Remove matching outer quotes.
            value = candidate.strip() or None

    return value


def save_fred_api_key(key, env_file=ENV_FILE):
    """Update the FRED key while keeping the other .env entries."""
    key = key.strip()
    if not FRED_KEY_PATTERN.fullmatch(key):
        raise ValueError("FRED keys must contain 32 lowercase letters or digits.")

    path = Path(env_file)
    if path.is_symlink():
        raise ValueError("Refusing to replace a symlinked credentials file.")

    # Remove old key assignments and add a single new one.
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    lines = [
        line for line in lines
        if not re.match(r"^\s*(?:export\s+)?FRED_API_KEY\s*=", line)
    ]
    lines.append(f"FRED_API_KEY={key}")

    # Write to a private temporary file, then replace .env in one step.
    descriptor, temporary = tempfile.mkstemp(prefix=".env-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        os.replace(temporary, path)
    finally:
        # If writing or replacing failed, remove the leftover temporary file.
        if os.path.exists(temporary):
            os.unlink(temporary)


def parse_month(value):
    """Turn a YYYY-MM string into a date on the first day of that month."""
    if not re.fullmatch(r"\d{4}-\d{2}", value):
        raise argparse.ArgumentTypeError("Use YYYY-MM")

    # The format check accepts 2019-13. The date conversion catches it.
    try:
        return date.fromisoformat(value + "-01")
    except ValueError:
        raise argparse.ArgumentTypeError("Use a valid month in YYYY-MM") from None


def month_range(start, end):
    """Yield a YYYY-MM label for each month, including both endpoints."""
    current = start
    while current <= end:
        yield current.isoformat()[:7]
        if current == end:
            break

        # Advance one month and roll the year forward after December.
        if current.month == 12:
            current = date(current.year + 1, 1, 1)
        else:
            current = date(current.year, current.month + 1, 1)


def fetch_json(endpoint, key, **params):
    """Request one FRED endpoint and return its parsed JSON response."""
    query = urlencode(dict(params, api_key=key, file_type="json"))
    url = f"{BASE_URL}/{endpoint}?{query}"

    for attempt in range(5):
        try:
            with urlopen(url, timeout=60) as response:
                payload = json.load(response)

            if "error_code" in payload:
                raise RuntimeError("FRED returned an API error")

            return payload

        except HTTPError as exc:
            # Retry rate limits and selected server errors. The URL contains the key,
            # so report only the status code and suppress the original traceback.
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 4:
                raise RuntimeError(
                    f"FRED request failed (HTTP {exc.code})"
                ) from None

        except (URLError, TimeoutError):
            if attempt == 4:
                raise RuntimeError(
                    "FRED connection failed after five attempts"
                ) from None

        # Wait 1, 2, 4, then 8 seconds between retry attempts.
        time.sleep(2 ** attempt)


def write_csv(path, fields, rows):
    """Write dictionary rows in the column order given by fields."""
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def download(key, start, end, output_dir):
    # Build the output calendar first so every requested month gets a CSV row.
    months = list(month_range(start, end))
    last_day = end.replace(day=calendar.monthrange(end.year, end.month)[1])

    values = {}    # Series ID -> month -> published value
    metadata = {}  # Series ID -> description, frequency, units, and other details
    raw = {}       # Series ID -> original API observation pages
    coverage = []  # One summary row per series

    for series_id in SERIES:
        # Check the series frequency and keep the metadata for the JSON record.
        response = fetch_json("series", key, series_id=series_id)
        info = response["seriess"][0]
        if info["frequency_short"] != "M":
            raise RuntimeError(f"Expected monthly frequency for {series_id}")
        metadata[series_id] = info

        observations, pages, offset = [], [], 0

        # Keep fetching until we reach the total count reported by FRED.
        while True:
            page = fetch_json(
                "series/observations",
                key,
                series_id=series_id,
                observation_start=start.isoformat(),
                observation_end=last_day.isoformat(),
                units="lin",
                sort_order="asc",
                limit=100000,
                offset=offset,
            )
            batch = page["observations"]
            pages.append(page)          # Keep the entire API response.
            observations.extend(batch)  # Add the individual dated records.
            offset += len(batch)         # Skip these records on the next request.

            if offset >= int(page["count"]):
                break
            if not batch:
                raise RuntimeError(f"Incomplete pagination for {series_id}")

        # Process all observations after the page loop has finished.
        column = {}
        for observation in observations:
            observation_date = observation["date"]
            month = observation_date[:7]

            # Require a first-of-month date, a requested month, and no duplicates.
            if observation_date != month + "-01" or month not in months or month in column:
                raise RuntimeError(
                    f"Unexpected or duplicate monthly date for {series_id}"
                )

            value = observation["value"]
            if value != ".":
                float(value)  # Check numeric format and keep the original text.
            column[month] = "" if value == "." else value

        # Store the completed column and calculate coverage once for this series.
        values[series_id] = column
        raw[series_id] = pages
        available = [month for month in months if column.get(month, "") != ""]
        coverage.append({
            "series_id": series_id,
            "expected_months": len(months),
            "available_months": len(available),
            "missing_months": len(months) - len(available),
            "first_available": available[0] if available else "",
            "last_available": available[-1] if available else "",
        })
        print(f"{series_id}: {len(available)}/{len(months)} months")

    # All series are ready. Build each CSV row by looking up the same month
    # in every series. An absent value leaves a blank cell.
    output_dir.mkdir(parents=True, exist_ok=True)
    rows = (
        {"month": month, **{
            series_id: values[series_id].get(month, "")
            for series_id in SERIES
        }}
        for month in months
    )
    write_csv(output_dir / "fred_monthly.csv", ["month", *SERIES], rows)
    write_csv(output_dir / "coverage.csv", list(coverage[0]), coverage)

    # Store the requested date range, series definitions, and observation pages.
    provenance = {
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "start_month": months[0],
        "end_month": months[-1],
        "series_metadata": metadata,
        "raw_api_responses": raw,
    }
    (output_dir / "metadata_and_raw.json").write_text(
        json.dumps(provenance, indent=2),
        encoding="utf-8",
    )
    print(f"Saved {len(months)} monthly rows to {output_dir.resolve()}")


def main():
    # Use these defaults when the script is launched without extra options.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=parse_month, default=parse_month("2000-01"))
    parser.add_argument("--end", type=parse_month, default=parse_month("2019-12"))
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parent / "data_output" / "fred_output",
    )
    args = parser.parse_args()

    if args.start > args.end:
        parser.error("--start must be on or before --end")

    key = get_fred_api_key()
    if not isinstance(key, str) or not FRED_KEY_PATTERN.fullmatch(key):
        parser.error("Set a valid FRED_API_KEY in the environment or run python3 setup_fred.py")

    try:
        download(key, args.start, args.end, args.output_dir)
    except (RuntimeError, ValueError, KeyError) as exc:
        parser.exit(1, f"Download failed: {exc}\n")


if __name__ == "__main__":
    main()