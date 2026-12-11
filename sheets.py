"""Google Sheets. Needs: pip install -r requirements.txt"""

from pathlib import Path
from urllib.parse import quote

import research

TAB = "Contacts"
API = "https://sheets.googleapis.com/v4/spreadsheets/"


class SheetError(Exception):
    """The message is safe to show on screen."""


def configured():
    return bool(research.setting("GOOGLE_SHEET_ID")
                and research.setting("GOOGLE_SERVICE_ACCOUNT_FILE"))


def url():
    return f"https://docs.google.com/spreadsheets/d/{research.setting('GOOGLE_SHEET_ID')}/edit"


def _session():
    try:
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2 import service_account
    except ImportError:
        raise SheetError("Google libraries are missing. Run: pip install -r requirements.txt")
    key_file = Path(__file__).parent / research.setting("GOOGLE_SERVICE_ACCOUNT_FILE")
    try:
        credentials = service_account.Credentials.from_service_account_file(
            str(key_file), scopes=["https://www.googleapis.com/auth/spreadsheets"])
    except (OSError, ValueError):
        raise SheetError("The service account file could not be read.")
    return AuthorizedSession(credentials)


def _call(session, method, path, **kwargs):
    try:
        response = session.request(
            method, API + research.setting("GOOGLE_SHEET_ID") + path, timeout=30, **kwargs)
    except Exception:  # network and sign-in failures come in many types
        raise SheetError("Google Sheets could not be reached.")
    if response.status_code == 403:
        raise SheetError("No access. Share the sheet with the service account as Editor, "
                         "and check that the Google Sheets API is enabled.")
    if not response.ok:
        raise SheetError(f"Google Sheets returned error {response.status_code}.")
    return response.json()


def _tab_id(session, tab=TAB):
    info = _call(session, "GET", "", params={"fields": "sheets.properties(title,sheetId)"})
    for sheet in info["sheets"]:
        if sheet["properties"]["title"] == tab:
            return sheet["properties"]["sheetId"]
    return None


def _add_tab(session, tab):
    reply = _call(session, "POST", ":batchUpdate",
                  json={"requests": [{"addSheet": {"properties": {"title": tab}}}]})
    return reply["replies"][0]["addSheet"]["properties"]["sheetId"]


def _span(width, header=False, tab=TAB):
    last = chr(ord("A") + width - 1)
    return quote(f"{tab}!A1:{last}1" if header else f"{tab}!A:{last}")


def _values(session, width, tab=TAB):
    return _call(session, "GET", f"/values/{_span(width, tab=tab)}").get("values", [])


def read_tab(tab, columns):
    """All rows of a tab, header included and padded to the columns. Creates the tab
    with that header if it does not exist yet, so people know what to fill in."""
    session = _session()
    if _tab_id(session, tab) is None:
        _add_tab(session, tab)
        _call(session, "PUT", f"/values/{_span(len(columns), header=True, tab=tab)}",
              params={"valueInputOption": "RAW"}, json={"values": [columns]})
        return [list(columns)]
    width = len(columns)
    return [(row + [""] * width)[:width] for row in _values(session, width, tab)]


def set_cell(tab, row, column, value):
    """Write one cell. row counts from 0 (the header); column counts from 0 (A)."""
    cell = quote(f"{tab}!{chr(ord('A') + column)}{row + 1}")
    _call(_session(), "PUT", f"/values/{cell}",
          params={"valueInputOption": "RAW"}, json={"values": [[value]]})


def hide_tab(tab):
    """Hide a tab people do not need to see (it stays in the file)."""
    session = _session()
    tab_id = _tab_id(session, tab)
    if tab_id is not None:
        _call(session, "POST", ":batchUpdate", json={"requests": [{"updateSheetProperties": {
            "properties": {"sheetId": tab_id, "hidden": True}, "fields": "hidden"}}]})


def put_row(tab, row, values):
    """Overwrite one whole row. row counts from 0 (the header)."""
    last = chr(ord("A") + len(values) - 1)
    cells = quote(f"{tab}!A{row + 1}:{last}{row + 1}")
    _call(_session(), "PUT", f"/values/{cells}",
          params={"valueInputOption": "RAW"}, json={"values": [values]})


def append_rows(tab, rows):
    width = max(len(r) for r in rows)
    _call(_session(), "POST", f"/values/{_span(width, tab=tab)}:append",
          params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
          json={"values": rows})


def tab_link(tab):
    session = _session()
    tab_id = _tab_id(session, tab)
    return f"{url()}#gid={tab_id}" if tab_id is not None else url()


def read_rows(columns, tab=TAB):
    session = _session()
    if _tab_id(session, tab) is None:
        return []
    width = len(columns)
    return [(row + [""] * width)[:width] for row in _values(session, width, tab)[1:]]


def write_rows(columns, company_name, rows, tab=TAB):
    """Add the rows, replacing any this company already had. Returns a link to the tab."""
    session = _session()
    tab_id = _tab_id(session, tab)
    if tab_id is None:
        tab_id = _add_tab(session, tab)

    width = len(columns)
    existing = _values(session, width, tab)
    if not existing:
        rows = [columns] + rows
    elif len(existing[0]) < width:
        # A column was added since the tab was created: extend its header.
        _call(session, "PUT", f"/values/{_span(width, header=True, tab=tab)}",
              params={"valueInputOption": "RAW"}, json={"values": [columns]})
    old = [i for i, row in enumerate(existing) if i and row and row[0] == company_name]

    # Add first, then delete, so a failure part-way never loses data.
    # RAW keeps text as text: no formulas run and phone numbers stay intact.
    _call(session, "POST", f"/values/{_span(width, tab=tab)}:append",
          params={"valueInputOption": "RAW"}, json={"values": rows})
    if old:
        _call(session, "POST", ":batchUpdate", json={"requests": [
            {"deleteDimension": {"range": {
                "sheetId": tab_id, "dimension": "ROWS", "startIndex": i, "endIndex": i + 1}}}
            for i in reversed(old)]})
    return f"{url()}#gid={tab_id}"


# ---- Read-only access to other Google Sheets (the sales dump and the client list) ----
# The app only reads these; it can never change them. Results are kept for a few minutes.
_external = {}
EXTERNAL_TTL = 300  # seconds


def _readonly_get(sheet_id, path, **params):
    """One read-only call to the Sheets API for a sheet shared with the service account."""
    try:
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2 import service_account
    except ImportError:
        raise SheetError("Google libraries are missing. Run: pip install -r requirements.txt")
    key_file = Path(__file__).parent / research.setting("GOOGLE_SERVICE_ACCOUNT_FILE")
    try:
        credentials = service_account.Credentials.from_service_account_file(
            str(key_file), scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    except (OSError, ValueError):
        raise SheetError("The service account file could not be read.")
    try:
        response = AuthorizedSession(credentials).get(API + sheet_id + path, params=params, timeout=60)
    except Exception:
        raise SheetError("Google Sheets could not be reached.")
    if response.status_code in (403, 404):
        raise SheetError("A shared sheet cannot be read. Share it with the service account "
                         "as Viewer.")
    if not response.ok:
        raise SheetError(f"Google Sheets returned error {response.status_code}.")
    return response.json()


def tab_titles(sheet_id, cache_seconds=EXTERNAL_TTL):
    """Names of every tab of another sheet (cached), so new tabs are picked up on their own."""
    import time
    key = (sheet_id, "\0tabs")
    hit = _external.get(key)
    if hit and time.time() - hit[0] < cache_seconds:
        return hit[1]
    titles = [x["properties"]["title"]
              for x in _readonly_get(sheet_id, "", fields="sheets.properties.title")["sheets"]]
    _external[key] = (time.time(), titles)
    return titles


def read_external(sheet_id, tab=None, cache_seconds=EXTERNAL_TTL):
    """All rows of one tab of another sheet, as lists of text. tab=None means the first tab.
    Raises SheetError with a plain message if the sheet cannot be read."""
    import time
    key = (sheet_id, tab)
    hit = _external.get(key)
    if hit and time.time() - hit[0] < cache_seconds:
        return hit[1]
    if tab is None:
        tab = tab_titles(sheet_id)[0]
    rows = _readonly_get(sheet_id, f"/values/{quote(chr(39) + tab + chr(39))}").get("values", [])
    _external[key] = (time.time(), rows)
    return rows
