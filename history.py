"""Sales and outreach history: "have we spoken to this company before?"

Reads the team's tracking sheets (read-only) and finds every earlier row for a company, so
the result card can show who spoke to them, when, and what happened. Notes are shown exactly
as written, with no AI summary and no cost: it is only a sheet read, kept for a few minutes.

Two sheets are checked (set their ids in .env / Render):
- SALES_SHEET_ID    the ABM master sheet (SAL, Revived SALs, Sheet16)
- OUTREACH_SHEET_ID the ABM Outreach sheet (SAL, Outbound, Dec Renewals)
The same row found in both sheets is shown once, with "also in" naming the other place; a
company found in both with different rows shows all of them. Columns are found by their
heading, so reordering columns is fine; a renamed heading needs adding to FIELDS below.
"""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import research
import sales_poc
import sheets

# "rounds" tabs hold several outreach rounds side by side (date, status, notes). The newest
# round with a status is shown; each round's date is the column before its status and its
# notes the column after.
# Every tab of each sheet is searched, including tabs added later. A tab with no company column
# is skipped on its own. Tabs below are skipped because they only repeat other tabs or are
# summaries; "rounds" tabs hold several outreach rounds side by side.
SOURCES = [
    {"label": "ABM master sheet", "setting": "SALES_SHEET_ID",
     "skip": ["Daily Tracker", "Sales mapping", "Dashboard", "SAL GRAPH", "Pivot Table 3",
              "Conversion Graph", "MCA registered Oct 24"],
     "rounds": {}},
    {"label": "ABM Outreach sheet", "setting": "OUTREACH_SHEET_ID",
     "skip": ["ABM_Calc", "POC Dashboard", "Leader"],
     "rounds": {"Dec Renewals": ["stage", "stages"]}},
]
# Headings that mark outreach rounds when a tab is not listed above (Outreach Status 1, 2, ...).
_ROUND = re.compile(r"^outreachstatus\d+$")

# What we show -> headings that may hold it (compared ignoring case, spaces and punctuation).
FIELDS = {
    "company": ["company", "company name", "account name", "customer name"],
    "contact": ["name", "names", "lead name", "poc name", "poc", "poc 1"],
    "email": ["email id", "email", "poc email", "email id 1"],
    "phone": ["contact", "contact number", "phone number", "phone", "phone 1", "poc phone"],
    "abm_poc": ["abm poc"],
    "sales_poc": ["sales poc"],
    "status": ["status", "stages"],
    "reached": ["reached date", "sal date"],
    "meeting_date": ["meeting date"],
    "meeting_link": ["meeting link"],
    "policy": ["product policy", "type of policy", "policy", "product name", "policy name"],
    "location": ["location", "region"],
    "notes": ["notes"],
    "notes_2": ["notes2", "notes 2"],
    "website": ["website"],
}
# Words that differ between how a company is written in two places.
_SUFFIX = re.compile(r"\b(private|pvt|limited|ltd|llp|inc|opc)\b")


def _key(text):
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def plain_name(name):
    """ "Acme Pvt. Ltd." and "ACME" both become "acme"."""
    text = _SUFFIX.sub(" ", re.sub(r"[^a-z0-9 ]", " ", str(name).lower()))
    return re.sub(r"[^a-z0-9]", "", text) or _key(name)


def _sheet_id(source):
    return research.setting(source["setting"])


def configured():
    return bool(research.setting("GOOGLE_SERVICE_ACCOUNT_FILE")
                and any(_sheet_id(s) for s in SOURCES))


def _columns(header):
    """Position of each field in this tab (None if the tab does not have it)."""
    keys = [_key(h) for h in header]
    found = {}
    for field, names in FIELDS.items():
        found[field] = next((keys.index(_key(n)) for n in names if _key(n) in keys), None)
    return found


def _date(text):
    """For sorting only. Accepts 5/7/2024 (month first) and 1-Sep-2025; unknown -> oldest."""
    for pattern in ("%m/%d/%Y", "%d-%b-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(text).strip(), pattern)
        except ValueError:
            continue
    return datetime.min


def _canonical(name, people):
    """ "Atharva Borade" and "atharva" both become the team's own spelling, "Atharva"."""
    first = re.split(r"\W+", str(name).strip().lower())[0] if str(name).strip() else ""
    if not first:
        return ""
    for person in people:
        if re.split(r"\W+", person.lower())[0] == first:
            return person
    return str(name).strip()


def _rows(source, tab_config, abm_people, sales_people):
    tab = tab_config["tab"]
    rows = sheets.read_external(_sheet_id(source), tab)
    if not rows:
        return []
    cols = _columns(rows[0])
    if cols["company"] is None:
        return []
    keys = [_key(h) for h in rows[0]]
    wanted = tab_config.get("rounds") or sorted({k for k in keys if _ROUND.match(k)})
    round_cols = [keys.index(k) for k in wanted if k in keys]
    for extra in wanted:  # repeated headings such as "Stages" x4
        if extra in keys:
            round_cols += [i for i, k in enumerate(keys) if k == extra and i not in round_cols]
    round_cols.sort()
    out = []
    for row in rows[1:]:
        cell = lambda i: row[i].strip() if i is not None and 0 <= i < len(row) else ""
        get = lambda f: cell(cols[f])
        if not get("company"):
            continue
        item = {"source": source["label"], "tab": tab, "last_activity": "",
                **{f: get(f) for f in FIELDS}}
        if round_cols:
            done = [i for i in round_cols if cell(i)]
            if done:  # the newest round that has a status
                i = done[-1]
                item["status"], item["last_activity"], item["notes"] = cell(i), cell(i - 1), cell(i + 1)
            else:
                item["status"] = ""
        item["abm_poc"] = _canonical(item["abm_poc"], abm_people)
        item["sales_poc"] = _canonical(item["sales_poc"], sales_people)
        out.append(item)
    return out


def _fingerprint(row):
    """Same company, person, stage and owners means the same data copied across sheets."""
    who = row["email"].lower() or _key(row["contact"])
    if not who:
        return None
    return (plain_name(row["company"]), who, _key(row["status"]),
            _key(row["abm_poc"]), _key(row["sales_poc"]))


def _latest(row):
    return max(_date(row["meeting_date"]), _date(row["reached"]), _date(row["last_activity"]))


def _merge(rows):
    """Keep one of each duplicate (the most recent), fill its blanks from the other, and
    note where else it was found."""
    kept, seen = [], {}
    where = lambda r: f"{r['source']} · {r['tab']}"
    for row in rows:
        row["also_in"] = []
        fp = _fingerprint(row)
        if fp is None or fp not in seen:
            kept.append(row)
            if fp is not None:
                seen[fp] = row
            continue
        first = seen[fp]
        winner, other = (row, first) if _latest(row) > _latest(first) else (first, row)
        for field, value in other.items():
            if field not in ("also_in", "source", "tab") and not winner.get(field):
                winner[field] = value
        winner["also_in"] = first["also_in"] + [where(other)]
        if winner is row:
            kept[kept.index(first)] = row
            seen[fp] = row
    return kept


def lookup(name, website=""):
    """Every earlier row for this company across the sheets, newest first. [] if none or not
    set up. Matches by company name (most tabs have no website column)."""
    if not configured():
        return []
    target = plain_name(name)
    if not target:
        return []
    abm_people, sales_people = sales_poc.abm_team(), sales_poc.people_names()
    found, errors, jobs = [], [], []
    for source in SOURCES:
        if not _sheet_id(source):
            continue
        try:
            skip = [x.strip() for x in source["skip"]]
            for tab_name in sheets.tab_titles(_sheet_id(source)):
                if tab_name.strip() not in skip:
                    jobs.append((source, {"tab": tab_name, "rounds": source["rounds"].get(tab_name.strip())}))
        except sheets.SheetError as error:
            errors.append(error)
            jobs.append(None)

    def read(job):
        source, tab_config = job
        return [r for r in _rows(source, tab_config, abm_people, sales_people)
                if plain_name(r["company"]) == target]

    real = [j for j in jobs if j]
    with ThreadPoolExecutor(max_workers=6) as pool:  # tabs are read side by side
        futures = [pool.submit(read, j) for j in real]
    for future in futures:
        try:
            found += future.result()
        except sheets.SheetError as error:
            errors.append(error)
    tried = len(jobs)
    if errors and len(errors) == tried:  # nothing could be read at all
        raise errors[-1]
    found = _merge(found)
    found.sort(key=_latest, reverse=True)
    return found
