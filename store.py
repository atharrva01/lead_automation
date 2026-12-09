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
    "Policy pointers",
    "Priority",
    "Email check",
    "Status",
]
STATUSES = ["", "Contacted", "Replied", "Meeting", "Not interested", "Won"]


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
    "Policy pointers",
    "Funding details",
    "Priority",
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


def _pad(rows, columns):
    """Rows saved before a column was added are shorter; fill the gaps."""
    return [(r + [""] * len(columns))[:len(columns)] for r in rows]


def read_sheet():
    if sheets.configured():
        return sheets.read_rows(SHEET_COLUMNS)
    try:
        with sheet_file().open(newline="", encoding="utf-8") as handle:
            return _pad(list(csv.reader(handle))[1:], SHEET_COLUMNS)
    except FileNotFoundError:
        return []


def write_rows(company_name, trigger, contacts, size="", similar="", policies="", priority=""):
    """Add one row per POC, replacing the company's old rows. A follow-up Status already
    set for a person is kept. Returns where the rows went."""
    old = [r for r in read_sheet() if r and r[0] == company_name]
    status_col = SHEET_COLUMNS.index("Status")
    kept = {r[2]: r[status_col] for r in old if len(r) > status_col}
    new = [[company_name, trigger, c["name"], c["email"], c["phone"], c["designation"], size,
            similar, policies, priority, c.get("email_check", ""), kept.get(c["name"], "")]
           for c in contacts]
    if sheets.configured():
        return sheets.write_rows(SHEET_COLUMNS, company_name, new)
    name_cell = _safe_cell(company_name)
    rows = [row for row in read_sheet() if row[0] != name_cell]
    rows += [[_safe_cell(v) for v in values] for values in new]
    _write_csv(sheet_file(), SHEET_COLUMNS, rows)
    return str(sheet_file())


def _write_csv(path, columns, rows):
    DATA_DIR.mkdir(exist_ok=True)
    temp = path.with_suffix(".tmp")
    with temp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        writer.writerows(rows)
    os.replace(temp, path)


def set_status(company_name, person, status):
    """Set the follow-up Status of one saved contact."""
    if status not in STATUSES:
        raise ValueError("unknown status")
    col = SHEET_COLUMNS.index("Status")
    rows = read_sheet()
    for i, r in enumerate(rows):
        if r and r[0] == company_name and len(r) > 2 and r[2] == person:
            if sheets.configured():
                sheets.set_cell(sheets.TAB, i + 1, col, status)  # +1 for the header row
            else:
                r += [""] * (len(SHEET_COLUMNS) - len(r))
                r[col] = status
                _write_csv(sheet_file(), SHEET_COLUMNS, rows)
            return True
    return False


def _briefs_file():
    return DATA_DIR / "briefs.csv"


def read_briefs():
    if sheets.configured():
        return sheets.read_rows(BRIEF_COLUMNS, BRIEFS_TAB)
    try:
        with _briefs_file().open(newline="", encoding="utf-8") as handle:
            return _pad(list(csv.reader(handle))[1:], BRIEF_COLUMNS)
    except FileNotFoundError:
        return []


def write_brief(values):
    """Save one brief row, replacing the company's earlier one. Returns where it went."""
    if sheets.configured():
        return sheets.write_rows(BRIEF_COLUMNS, values[0], [values], BRIEFS_TAB)
    name_cell = _safe_cell(values[0])
    rows = [row for row in read_briefs() if row[0] != name_cell]
    rows.append([_safe_cell(v) for v in values])
    _write_csv(_briefs_file(), BRIEF_COLUMNS, rows)
    return str(_briefs_file())


def _same(a, b):
    plain = lambda t: "".join(ch for ch in str(t).lower() if ch.isalnum())
    return plain(a) == plain(b)


def already_have(company_name):
    """What we already hold for this company: people in Contacts and a saved brief."""
    people = [r for r in read_sheet() if r and _same(r[0], company_name)]
    brief = next((r for r in read_briefs() if r and _same(r[0], company_name)), None)
    return {"contacts": len(people),
            "brief_date": (brief[BRIEF_COLUMNS.index("Date")] if brief and len(brief) > 7 else "")}
