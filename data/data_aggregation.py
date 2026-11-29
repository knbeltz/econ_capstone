"""Build the country-month panel from local GEM, FRED, monetary shocks, BCRP, and IMF files."""

import posixpath
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
import numpy as np
import pandas as pd


# Resolve paths relative to this script so they work from any working directory.
DATA_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = DATA_DIR / "data_output"
GEM_DIR = OUTPUT_DIR / "gem_output"
FRED_FILE = OUTPUT_DIR / "fred_output" / "fred_monthly.csv"
FF4_FILE = DATA_DIR / "FF4_shocks_data.xlsx"
BCRP_FILE = OUTPUT_DIR / "bcrp_output" / "embig_monthly_2000_2019.csv"
IMF_DIR = OUTPUT_DIR / "imf_output"
PANEL_FILE = OUTPUT_DIR / "monthly_panel.csv"

# Excel uses this XML namespace for elements such as sheets, rows, and cells.
# The short prefix "m" lets us search for tags such as "m:row" below.
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}

# Rename the World Bank indicator codes to names used throughout the panel.
GEM_COLUMNS = {
    "DPANUSSPB": "nominal_fx",
    "IPTOTSAKD": "industrial_production",
    "CPTOTSAXN": "domestic_cpi",
}
GEM_US_CPI = "US CPI Indicator"

# Each entry maps an input column to its new natural-log column.
LOG_COLUMNS = {
    "real_fx": "log_real_fx",
    "nominal_fx": "log_nominal_fx",
    "industrial_production": "log_ip",
    "domestic_cpi": "log_domestic_cpi",
    GEM_US_CPI: "log_gem_us_cpi",
    "us_cpi": "log_us_cpi",
    "us_pce_nominal": "us_log_pce_nominal",
    "us_pce_real": "us_log_pce_real",
    "us_industrial_production": "us_log_ip",
    "embig_spread_bps": "log_embig_spread_bps",
    "imf_tbill_yield_pct": "log_imf_tbill_yield_pct",
    "imf_government_bond_yield_pct": "log_imf_government_bond_yield_pct",
}


def gem_output():
    """Load the EME observations and attach GEM's U.S. CPI by month."""
    countries = pd.read_csv(GEM_DIR / "gem_monthly_2000_2019.csv")
    countries = countries.rename(columns=GEM_COLUMNS)

    # Load only the date and CPI columns from the U.S. GEM file.
    us_cpi = pd.read_csv(
        GEM_DIR / "usa_cpi_monthly_2000_2019.csv",
        usecols=["month", "CPTOTNSXN"],
    ).rename(columns={"CPTOTNSXN": GEM_US_CPI})

    # Many countries can share the same month on the left. The U.S. file
    # must have at most one row per month so the merge cannot multiply rows.
    # A left merge keeps EME rows even if the U.S. CPI is missing.
    return countries.merge(us_cpi, how="left", on="month", validate="many_to_one")


def fred_output():
    """Load the monthly U.S. data and rename the FRED columns."""
    fred = pd.read_csv(FRED_FILE)

    # Accept either of the column names used in the source CSV.
    real_pce_column = "PCE96" if "PCE96" in fred else "PCEC96"
    cpi_column = "CPIUSCL" if "CPIUSCL" in fred else "CPIAUCSL"

    return fred.rename(columns={
        "FEDFUNDS": "us_federal_funds_rate",
        "PCE": "us_pce_nominal",
        real_pce_column: "us_pce_real",
        cpi_column: "us_cpi",
        "INDPRO": "us_industrial_production",
    })


def bcrp_output():
    """Reshape monthly EMBIG spreads from country columns to country-month rows."""
    return pd.read_csv(BCRP_FILE).rename(columns={"date": "month"}).melt(
        id_vars="month", var_name="country", value_name="embig_spread_bps"
    )


def imf_output():
    """Load IMF yields in percent per annum and fill gaps from the older extract."""
    keys = ["country_code", "month"]
    indicators = {
        "GSTBILY_RT_PT_A_PT": "imf_tbill_yield_pct",
        "S13BOND_RT_PT_A_PT": "imf_government_bond_yield_pct",
    }
    yields = pd.read_csv(
        IMF_DIR / "imf_yields_monthly_2000_2019.csv",
        usecols=[*keys, *indicators],
    ).set_index(keys, verify_integrity=True)

    # The older file's header identifies a government bond yield.
    bond_code = "S13BOND_RT_PT_A_PT"
    older_bond_yields = pd.read_csv(
        IMF_DIR / "imf_tbill_monthly_2000_2019.csv",
        usecols=[*keys, bond_code],
    ).set_index(keys, verify_integrity=True)
    return yields.combine_first(older_bond_yields).rename(columns=indicators).reset_index()


def real_and_log(panel):
    """Calculate the bilateral real exchange rate and add log columns."""
    panel = panel.copy()

    # A row is usable only when all three inputs are positive and finite.
    # axis=1 checks across the three columns within each country-month row.
    inputs = panel[["nominal_fx", GEM_US_CPI, "domestic_cpi"]]
    valid = inputs.gt(0).all(axis=1) & np.isfinite(inputs).all(axis=1)

    # With nominal FX quoted in local currency units per U.S. dollar,
    # calculate real FX as nominal FX × U.S. CPI ÷ domestic CPI.
    # .where(valid) replaces invalid inputs with missing values.
    panel["real_fx"] = panel["nominal_fx"].where(valid) * (
        panel[GEM_US_CPI].where(valid) / panel["domestic_cpi"].where(valid)
    )

    # Keep the original levels and add a separate log column for each.
    # Mask invalid values before taking logs. These are log levels.
    for source, target in LOG_COLUMNS.items():
        if source in panel:
            values = panel[source]
            panel[target] = np.log(values.where(values.gt(0) & np.isfinite(values)))

    return panel


# Workbook reader adapted from the capstone's existing eme_pipeline.ff4 module.
def read_events(path, sheet="Monetary Events", *, series="FF4"):
    """Extract individual dates and surprises for a series in the source workbook."""
    # An .xlsx file is a ZIP archive containing XML files. The workbook
    # XML lists the worksheet names and gives each sheet a relationship ID.
    with zipfile.ZipFile(path) as archive:
        book = ET.fromstring(archive.read("xl/workbook.xml"))
        selected = next(
            (s for s in book.findall("m:sheets/m:sheet", NS)
             if s.attrib["name"] == sheet),
            None,
        )
        if selected is None:
            raise ValueError(f"Missing sheet: {sheet}")

        # Look up the worksheet's actual XML path using its relationship ID.
        rel_id = selected.attrib[
            "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        ]
        relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        target = next(r.attrib["Target"] for r in relationships if r.attrib["Id"] == rel_id)
        member = (
            target.lstrip("/")
            if target.startswith("/")
            else posixpath.normpath("xl/" + target)
        )

        # Excel sometimes stores text once in a shared string table.
        # A cell can then point to the text by its position in this list.
        strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            strings = ["".join(s.itertext()) for s in shared.findall("m:si", NS)]

        def value(cell):
            """Decode the text or number stored in one Excel cell."""
            if cell.find("m:f", NS) is not None:
                raise ValueError(f"Formula in source Date/{series} cell")

            # Some strings are stored directly inside the cell.
            if cell.attrib.get("t") == "inlineStr":
                return "".join(cell.find("m:is", NS).itertext())

            stored = cell.find("m:v", NS)
            if stored is None:
                return None
            if cell.attrib.get("t") == "s":
                return strings[int(stored.text)]
            return stored.text

        rows = ET.fromstring(archive.read(member)).findall("m:sheetData/m:row", NS)

        # Map the first row's header text to the Excel column letter.
        # For example, if A1 contains "Date", headers["Date"] becomes "A".
        headers = {
            value(cell): "".join(filter(str.isalpha, cell.attrib["r"]))
            for cell in rows[0]
        }
        date_column, shock_column = headers["Date"], headers[series]

        # Excel stores dates as day counts. The workbook setting tells us
        # which date origin to use when converting those numbers.
        properties = book.find("m:workbookPr", NS)
        uses_1904 = properties is not None and properties.get("date1904") in ("1", "true")
        origin = "1904-01-01" if uses_1904 else "1899-12-30"

        records = []
        for row in rows[1:]:
            cells = {
                "".join(filter(str.isalpha, cell.attrib["r"])): cell
                for cell in row
            }
            raw_date = value(cells[date_column]) if date_column in cells else None
            if raw_date is None:
                continue

            event_date = pd.to_datetime(float(raw_date), unit="D", origin=origin)
            raw_shock = value(cells[shock_column]) if shock_column in cells else None

            # Keep dated events with missing values. The monthly step
            # needs those rows to detect months with incomplete shock data.
            records.append((
                event_date.strftime("%Y-%m-%d"),
                float(raw_shock) if raw_shock is not None else np.nan,
            ))

    change_column = f"{series.lower()}_change_pp"
    events = pd.DataFrame(records, columns=["date", change_column])
    if events["date"].duplicated().any():
        raise ValueError("Duplicate event dates")
    if np.isinf(events[change_column]).any():
        raise ValueError(f"Nonfinite {series} value")

    return events.sort_values("date").reset_index(drop=True)


def monthly_ff4(events, months):
    """Aggregate FF4 surprises using the shared monthly shock calculation."""
    return monthly_shock(events, months, series="FF4")


def monthly_shock(events, months, *, series):
    """Aggregate event-level surprises to the panel's monthly dates."""
    first, last = months.min(), months.max()
    series_key = series.lower()

    # Include one month before the panel starts so .diff() can calculate
    # the first panel month's change using the preceding month's total.
    calendar = pd.period_range(first - 1, last, freq="M")

    # Convert each event date to its month, then group observations by month.
    event_months = pd.to_datetime(events["date"]).dt.to_period("M")
    grouped = events[f"{series_key}_change_pp"].groupby(event_months)

    # .size() counts every dated event. .count() counts events with a shock value.
    counts = grouped.size().reindex(calendar, fill_value=0)
    observed = grouped.count().reindex(calendar, fill_value=0)

    # Sum the surprises within each month. Use zero for months with no
    # listed events and a missing total if any listed event lacks a shock value.
    totals = grouped.sum(min_count=1).reindex(calendar)
    totals = totals.mask(counts.eq(0), 0).mask(observed.lt(counts))

    result = pd.DataFrame({
        f"us_{series_key}_monthly_change_pp": totals,
        f"us_{series_key}_mom_change_pp": totals.diff(),  # This month's sum minus last month's.
        f"us_{series_key}_event_count": counts,
        f"us_{series_key}_observed_event_count": observed,
    }).reindex(months.unique().sort_values())

    # Put the month in a regular YYYY-MM column for the final merge.
    result.insert(0, "month", result.index.astype(str))
    return result.reset_index(drop=True)


def build_panel():
    """Combine domestic and U.S. series on the GEM country-month panel."""
    gem = gem_output()

    # Each country should contribute at most one row for a given month.
    if gem.duplicated(["country_code", "month"]).any():
        raise ValueError("GEM contains duplicate country-month rows.")

    # Every country in a given month gets the same U.S. observations.
    panel = gem.merge(fred_output(), how="left", on="month", validate="many_to_one")

    # Aggregate the workbook to one row per month before merging.
    panel_months = pd.PeriodIndex(panel["month"], freq="M")
    ff4 = monthly_ff4(read_events(FF4_FILE), panel_months)
    panel = panel.merge(ff4, how="left", on="month", validate="many_to_one")
    panel = panel.merge(
        bcrp_output(), how="left", on=["country", "month"], validate="one_to_one"
    )
    panel = panel.merge(
        imf_output(), how="left", on=["country_code", "month"], validate="one_to_one"
    )
    panel = real_and_log(panel)
    ed4 = monthly_shock(read_events(FF4_FILE, series="ED4"), panel_months, series="ED4")
    ff1 = monthly_shock(read_events(FF4_FILE, series="FF1"), panel_months, series="FF1")

    return (
    panel
    .merge(ff1, how="left", on="month", validate="many_to_one")
    .merge(ed4, how="left", on="month", validate="many_to_one")
    )
 


if __name__ == "__main__":
    # Build and write the panel when this file is run directly.
    panel = build_panel()
    panel.to_csv(PANEL_FILE, index=False)
    print(f"Wrote {len(panel):,} country-month rows to {PANEL_FILE}")
