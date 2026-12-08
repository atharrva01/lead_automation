"""The inbox: a "New companies" tab where newly funded companies are queued.

Anyone with the sheet (or a form, Zapier, etc.) adds a row with a name and website.
The app picks the oldest row with an empty Status, researches it, and writes the
outcome back to the Status column. The queue lives in the sheet, so it survives
restarts on Render's free plan. Without Google Sheets it uses data/inbox.csv."""

import csv
import datetime
import os

import sheets
import store

TAB = "New companies"
COLUMNS = ["Company name", "Website", "Funding round", "Source link", "Status"]
STATUS = COLUMNS.index("Status")


def _file():
    return store.DATA_DIR / "inbox.csv"


def _read():
    """All rows, header first."""
    if sheets.configured():
        return sheets.read_tab(TAB, COLUMNS)
    try:
        with _file().open(newline="", encoding="utf-8") as handle:
            rows = [(r + [""] * len(COLUMNS))[:len(COLUMNS)] for r in csv.reader(handle)]
    except FileNotFoundError:
        rows = []
    if not rows:
        rows = [list(COLUMNS)]
        _write_local(rows)
    return rows


def _write_local(rows):
    store.DATA_DIR.mkdir(exist_ok=True)
    temp = _file().with_suffix(".tmp")
    with temp.open("w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows(rows)
    os.replace(temp, _file())


def pending():
    """Rows still to do, oldest first."""
    return [{"row": i, "name": r[0].strip(), "website": r[1].strip(),
             "round": r[2].strip(), "source": r[3].strip()}
            for i, r in enumerate(_read()) if i and r[0].strip() and not r[STATUS].strip()]


def link():
    if sheets.configured():
        return sheets.tab_link(TAB)
    return str(_file())


def today():
    return datetime.date.today().isoformat()


def mark(name, status, row=None):
    """Set the Status of a company's row. The row number is checked against the name,
    since people may have added or deleted rows in the meantime."""
    rows = _read()
    key = name.strip().lower()
    if row is None or not (0 < row < len(rows)) or rows[row][0].strip().lower() != key:
        matches = [i for i, r in enumerate(rows)
                   if i and r[0].strip().lower() == key and not r[STATUS].startswith("Saved")]
        if not matches:
            return
        row = matches[0]
    if sheets.configured():
        sheets.set_cell(TAB, row, STATUS, status)
    else:
        rows[row][STATUS] = status
        _write_local(rows)
