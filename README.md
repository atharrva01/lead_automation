# Lead Desk (version 1)

## Run

    pip install -r requirements.txt
    python3 server.py

Open http://localhost:8000. Stop with Ctrl+C. Tests: `python3 -m unittest -v`.

## Current state: partly connected

The description, LinkedIn link and company size are real (`research.py`: company
website, Gemini, and the `harvestapi/linkedin-company` Apify actor, about $0.004
per company). The POC rules use the bottom of LinkedIn's size range.
People are real too (`harvestapi/linkedin-company-employees`, about $0.05 per
search, only when the button is clicked). Emails come from Hunter.io (`services.py`, demo only); phone
numbers are usually "Not available". "Save" writes to
the `Contacts` tab of the Google Sheet (`sheets.py`), or to `data/test_sheet.csv` if
no sheet is set up. Saving a company again replaces its rows, including any
hand edits to them. Columns are set in `SHEET_COLUMNS` in `store.py`; add new ones
at the end, and widen the `A:G` ranges in `sheets.py`.

| To connect | Change |
|---|---|
| DeBounce, EazyReach (replacing Hunter) | `find_contact` in `services.py` |

The page's status banner and "test sheet" labels need updating when real
services are connected.

POC rules are in `rules.py`.

## Keys

Keys go in `.env` (ignored by git). Read so far: `GEMINI_API_KEY`, `APIFY_TOKEN`, `HUNTER_API_KEY`, `GOOGLE_SHEET_ID`,
`GOOGLE_SERVICE_ACCOUNT_FILE`.
