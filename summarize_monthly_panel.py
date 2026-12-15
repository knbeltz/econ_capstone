"""Print descriptive statistics for the capstone monthly panel."""

import argparse
import csv
import math
from pathlib import Path
from statistics import mean, stdev


VARIABLES = (
    "nominal_fx",
    "industrial_production",
    "domestic_cpi",
    "us_federal_funds_rate",
    "us_pce_nominal",
    "us_industrial_production",
    "us_cpi",
    "us_ff4_monthly_change_pp",
    "us_ff4_event_count",
    "embig_spread_bps",
    "imf_government_bond_yield_pct",
)
MISSING_VALUES = {"", "na", "n/a", "nan", "null", "none", "<na>"}


def read_values(path):
    values = {variable: [] for variable in VARIABLES}
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        missing = [name for name in VARIABLES if name not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"Missing CSV columns: {', '.join(missing)}")

        for row in reader:
            for variable in VARIABLES:
                raw = (row[variable] or "").strip()
                if raw.lower() in MISSING_VALUES:
                    continue
                try:
                    value = float(raw)
                    if not math.isfinite(value):
                        raise ValueError("expected a finite number")
                except ValueError as error:
                    raise ValueError(
                        f"CSV line {reader.line_num}, {variable}: invalid value {raw!r}"
                    ) from error
                values[variable].append(value)
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "csv_path", type=Path, nargs="?", default=Path("data/data_output/monthly_panel.csv")
    )
    args = parser.parse_args()
    try:
        values = read_values(args.csv_path)
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(1, f"{args.csv_path}: {error}\n")

    print(f"{'Variable':<30} {'N':>8} {'Mean':>14} {'Std. dev.':>14} {'Min':>14} {'Max':>14}")
    for variable, observations in values.items():
        count = len(observations)
        stats = (
            mean(observations) if count else None,
            stdev(observations) if count > 1 else None,
            min(observations) if count else None,
            max(observations) if count else None,
        )
        formatted = [f"{value:>14.6g}" if value is not None else f"{'NA':>14}" for value in stats]
        print(f"{variable:<30} {count:>8} " + " ".join(formatted))


if __name__ == "__main__":
    main()
