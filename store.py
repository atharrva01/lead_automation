"""Local storage, and the output sheet: Google Sheets if set up, else a local CSV."""

import csv
import json
import os
from pathlib import Path

import sheets

DATA_DIR = Path(__file__).parent / "data"

SHEET_COLUMNS = [
    "Company name",
    "Recent trigger",
    "POC name",
    "Email",
    "Contact number",
    "Designation",
    "Company size",
    "Similar clients",
]


BRIEFS_TAB = "Briefs"
BRIEF_COLUMNS = [
    "Company name",
    "Website",
    "Recent trigger",
    "Company size",
    "LinkedIn page",
    "Brief",
    "Similar clients",
    "Date",
]


def _companies_file():
    return DATA_DIR / "companies.json"


def sheet_file():
    return DATA_DIR / "test_sheet.csv"


def load_companies():
    try:
        return json.loads(_companies_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def save_company(company):
    companies = load_companies()
    companies[company["id"]] = company
    DATA_DIR.mkdir(exist_ok=True)
    temp = _companies_file().with_suffix(".tmp")
    temp.write_text(json.dumps(companies, indent=2), encoding="utf-8")
    os.replace(temp, _companies_file())


def _safe_cell(value):
    """Stop spreadsheet apps from running a cell as a formula."""
    return "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


def read_sheet():
    if sheets.configured():
        return sheets.read_rows(SHEET_COLUMNS)
    try:
        with sheet_file().open(newline="", encoding="utf-8") as handle:
            return list(csv.reader(handle))[1:]
    except FileNotFoundError:
        return []


def write_rows(company_name, trigger, contacts, size="", similar=""):
    """Add one row per POC, replacing the company's old rows. Returns where they went."""
    if sheets.configured():
        return sheets.write_rows(SHEET_COLUMNS, company_name, [
            [company_name, trigger, c["name"], c["email"], c["phone"], c["designation"], size, similar]
            for c in contacts])
    name_cell = _safe_cell(company_name)
    rows = [row for row in read_sheet() if row[0] != name_cell]
    for c in contacts:
        values = [company_name, trigger, c["name"], c["email"], c["phone"], c["designation"], size, similar]
        rows.append([_safe_cell(v) for v in values])

    DATA_DIR.mkdir(exist_ok=True)
    temp = sheet_file().with_suffix(".tmp")
    with temp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(SHEET_COLUMNS)
        writer.writerows(rows)
    os.replace(temp, sheet_file())
    return str(sheet_file())


def _briefs_file():
    return DATA_DIR / "briefs.csv"


def read_briefs():
    if sheets.configured():
        return sheets.read_rows(BRIEF_COLUMNS, BRIEFS_TAB)
    try:
        with _briefs_file().open(newline="", encoding="utf-8") as handle:
            return list(csv.reader(handle))[1:]
    except FileNotFoundError:
        return []


def write_brief(values):
    """Save one brief row, replacing the company's earlier one. Returns where it went."""
    if sheets.configured():
        return sheets.write_rows(BRIEF_COLUMNS, values[0], [values], BRIEFS_TAB)
    name_cell = _safe_cell(values[0])
    rows = [row for row in read_briefs() if row[0] != name_cell]
    rows.append([_safe_cell(v) for v in values])
    DATA_DIR.mkdir(exist_ok=True)
    temp = _briefs_file().with_suffix(".tmp")
    with temp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(BRIEF_COLUMNS)
        writer.writerows(rows)
    os.replace(temp, _briefs_file())
    return str(_briefs_file())
