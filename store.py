"""Local storage, and the output sheet: Google Sheets if set up, else a local CSV."""

import base64
import csv
import json
import os
import threading
import zlib
from datetime import datetime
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
    "Website",
    "ABM POC",
    "Sales POC",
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
    "Location",
    "Sales POC",
    "ABM POC",
]


def _companies_file():
    return DATA_DIR / "companies.json"


def sheet_file():
    return DATA_DIR / "test_sheet.csv"


# Each company's full research is also kept in a hidden "_research" tab of the sheet,
# so it survives restarts on Render's free plan. The local file is only a fast cache.
RESEARCH_TAB = "_research"
RESEARCH_COLUMNS = ["ID", "Company name", "Website", "Updated", "Data", "Data 2", "Data 3", "Data 4"]
CHUNK = 45_000  # a Google Sheets cell holds at most 50,000 characters
_dirty = set()
_hydrated = False
_lock = threading.Lock()
_flush_lock = threading.Lock()  # one copy to the sheet at a time, so no duplicate rows


def _encode(company):
    """Compressed JSON, split into cell-sized pieces."""
    text = base64.b64encode(zlib.compress(json.dumps(company).encode(), 9)).decode()
    chunks = [text[i:i + CHUNK] for i in range(0, len(text), CHUNK)]
    if len(chunks) > len(RESEARCH_COLUMNS) - 4:  # very large: drop the bulky search results
        slim = {k: v for k, v in company.items() if k not in ("suggestions", "directors")}
        return _encode({**slim, "suggestions": [], "directors": []})
    return chunks


def _decode(chunks):
    return json.loads(zlib.decompress(base64.b64decode("".join(chunks))))


def _read_local():
    try:
        return json.loads(_companies_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _write_local(companies):
    DATA_DIR.mkdir(exist_ok=True)
    temp = _companies_file().with_suffix(".tmp")
    temp.write_text(json.dumps(companies, indent=2), encoding="utf-8")
    os.replace(temp, _companies_file())


def _hydrate():
    """Once per start: bring back research saved in the sheet before a restart."""
    global _hydrated
    with _lock:
        if _hydrated or not sheets.configured():
            return
        rows = sheets.read_tab(RESEARCH_TAB, RESEARCH_COLUMNS)
        if len(rows) == 1:  # just created
            sheets.hide_tab(RESEARCH_TAB)
        companies = _read_local()
        in_sheet = set()
        for row in rows[1:]:
            in_sheet.add(row[0])
            if row[0] and row[0] not in companies and row[4]:
                try:
                    companies[row[0]] = _decode(row[4:])
                except (ValueError, zlib.error):
                    continue
        _write_local(companies)
        _dirty.update(cid for cid in companies if cid not in in_sheet)  # older local research
        _hydrated = True


def load_companies():
    try:
        _hydrate()
    except sheets.SheetError:
        pass  # the local cache still works; the sheet is tried again next time
    return _read_local()


def save_company(company):
    with _lock:
        companies = _read_local()
        companies[company["id"]] = company
        _write_local(companies)
        _dirty.add(company["id"])


def flush():
    """Copy companies changed during this request to the hidden research tab."""
    if not sheets.configured():
        _dirty.clear()
        return
    with _flush_lock:
        _flush()


def _flush():
    with _lock:
        ids, companies = set(_dirty), _read_local()
        _dirty.clear()
    if not ids:
        return
    try:
        rows = sheets.read_tab(RESEARCH_TAB, RESEARCH_COLUMNS)
        where = {row[0]: i for i, row in enumerate(rows) if i and row[0]}
        new = []
        for cid in ids:
            company = companies.get(cid)
            if not company:
                continue
            values = [cid, company.get("name", ""), company.get("website", ""),
                      datetime.now().isoformat(timespec="seconds"), *_encode(company)]
            values += [""] * (len(RESEARCH_COLUMNS) - len(values))  # clear old pieces
            if cid in where:
                sheets.put_row(RESEARCH_TAB, where[cid], values)
            else:
                new.append(values)
        if new:
            sheets.append_rows(RESEARCH_TAB, new)
    except sheets.SheetError:
        with _lock:
            _dirty.update(ids)  # try again after the next request
        raise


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


def write_rows(company_name, trigger, contacts, size="", similar="", policies="", priority="",
               website="", abm_poc="", sales_poc=""):
    """Add one row per POC, replacing the company's old rows. A follow-up Status already
    set for a person is kept. Returns where the rows went."""
    old = [r for r in read_sheet() if r and r[0] == company_name]
    status_col = SHEET_COLUMNS.index("Status")
    kept = {r[2]: r[status_col] for r in old if len(r) > status_col}
    new = [[company_name, trigger, c["name"], c["email"], c["phone"], c["designation"], size,
            similar, policies, priority, c.get("email_check", ""), kept.get(c["name"], ""),
            website, abm_poc, sales_poc]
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


def domain(url):
    """ "https://www.Acme.com/about" -> "acme.com". Empty for no website."""
    url = str(url or "").strip().lower()
    host = url.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0]
    return host[4:] if host.startswith("www.") else host


def _same(a, b):
    plain = lambda t: "".join(ch for ch in str(t).lower() if ch.isalnum())
    return plain(a) == plain(b)


def same_company(row_name, row_website, name, website):
    """Same company if the names match or, when both are known, the websites do."""
    return _same(row_name, name) or bool(domain(website) and domain(row_website) == domain(website))


def already_have(company_name, website=""):
    """What we already hold for this company: people in Contacts and a saved brief."""
    site = SHEET_COLUMNS.index("Website")
    people = [r for r in read_sheet() if r and same_company(r[0], r[site], company_name, website)]
    bsite = BRIEF_COLUMNS.index("Website")
    brief = next((r for r in reversed(read_briefs())
                  if r and same_company(r[0], r[bsite], company_name, website)), None)
    return {"contacts": len(people),
            "brief_date": brief[BRIEF_COLUMNS.index("Date")] if brief else ""}
