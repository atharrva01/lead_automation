# Bima Bridge

A small web app that automates B2B prospect research. Give it a company name and
website, and it describes the company, finds the right points of contact, looks up
their emails and saves the reviewed list to Google Sheets.

## The problem

Researching one prospect by hand means reading its website, checking its LinkedIn
page, deciding whom to contact based on company size, searching for those people,
finding their emails in another tool and copying everything into a spreadsheet.
Bima Bridge puts those steps on one screen, with a person approving the contacts.

## How it works

```mermaid
flowchart TD
    A[Company name, website, funding trigger] --> B[Read website]
    B --> C[Gemini: short description]
    B --> D[Apify: LinkedIn company size]
    D --> E[Rules: target roles for that size]
    E --> F[Apify: people at the company, short profiles]
    F --> F2[Rules + Gemini: who really holds a target role]
    F2 --> G{Human review: approve, reject or add}
    G --> H[EazyReach: email and phone lookup]
    H --> I[(Google Sheets)]
```

## Features

- **Company profile:** a plain-language description, the LinkedIn page and the
  company size. Anything that cannot be found is left for you to fill in.
- **Size-based targeting:** different roles for different company sizes.
- **Human in the loop:** emails are looked up only for people you tick.
- **Manual additions:** add anyone the search missed.
- **Policy pointers:** every company gets up to four BimaKavach policies that fit its
  business (from Directors and Officers to Marine), each with a one-line reason.
- **Priority:** High, Medium or Low from recent funding, company size, closeness to our
  clients and how many policies fit. Hover the badge for the reasons.
- **Funding details:** amount, round, investors and date, read from the source link.
- **Never researched twice:** a company already in the sheet (matched by name or
  website) or in our client list is shown from saved data, with notes such as "Already
  our client" or "Already prospected"; "Research again" forces a fresh lookup.
- **Already known:** flags companies that are already our clients, already have
  contacts saved or already have a brief.
- **Briefs in bulk:** paste up to 50 "name, website" lines; companies that already have a
  brief are skipped unless you ask to redo them.
- **Directors:** for Indian companies, the CIN is picked up from the website footer (or
  typed in) and EazyReach returns the listed directors; their email and phone are looked
  up by DIN.
- **Email check:** with a DeBounce key, every email is checked before saving
  (Safe to send, Risky, Invalid or Unknown).
- **Follow-up:** a Status column (Contacted, Replied, Meeting, Not interested, Won),
  set from the table; saving a company again keeps it.
- **Reopen:** click a company in the table to see its research again.
- **Slack:** "Send summary to Slack" posts counts, follow-up status and high-priority
  companies (needs `SLACK_WEBHOOK_URL`).
- **Two kinds of company:** *Prospect* finds people and their contacts; *Brief only*
  saves a short summary, size, LinkedIn page and similar clients to a separate
  `Briefs` tab, with no people search or contact lookups. The dashboard has a tab for each.
- **Role check beyond the title:** small companies (50 or fewer) are searched
  without a title filter; bigger ones with every common wording of the target roles.
  Each person's current designation, headline and about text are then checked. Rules
  know other wordings ("Chief Executive Officer", "Manager - Finance") and ignore
  misleading ones ("Founder's Office", "Ex-CFO", "Assistant to the CEO"); Gemini gives
  the final answer with a reason. About $0.06 of Apify credit per search. See `poc.py`.
- **Honest results:** doubtful emails are marked unconfirmed, and people whose
  role or employer looks wrong are flagged.
- **Cost control:** spending caps on scraper runs, people search only on click,
  and email results reused for the same company entry.
- **Clean output:** saving a company again replaces its rows.
- **Inbox:** queue newly funded companies in a sheet tab and research them one
  click at a time, with each row's progress written back to the sheet.

### Inbox

The app creates a **New companies** tab in the same Google Sheet the first time it
loads. Add one row per company:

| Company name | Website | Funding round | Source link | Status |
|---|---|---|---|---|
| Acme | acme.com | Series A | https://news.example/acme | *(leave empty)* |

Rows can come from anyone with the sheet, a Google Form, or Zapier/Make. **From
inbox** in the app takes the oldest row with an empty Status, researches it and
opens it at the profile step. The Status column then reads `Researched <date>`,
`Saved 3 contact(s), <date>` once contacts are saved, or `Skipped: <reason>` if the
row could not be used (fix it and clear the Status to retry). The queue lives in
the sheet, so it survives restarts on Render's free plan. Without Google Sheets it
uses `data/inbox.csv`.

### Targeting rules

| Company size | Target roles |
|---|---|
| 1–10 | Founder, Co-founder |
| 11–50 | Founder, Co-founder, CEO, Finance Manager |
| 51–200 | CFO, Finance Head, Finance Manager, Founder |
| 201–999 | CFO, Finance Director, Finance Controller, Finance Manager |
| 1,000+ | No automatic suggestions |

LinkedIn reports size as a range; the rules use the bottom of that range. Edit
them in `rules.py`.

## Tech stack

| Part | Used |
|---|---|
| Backend | Python standard library HTTP server |
| Frontend | HTML, CSS and JavaScript, no framework |
| Descriptions | Google Gemini API, with fallback models |
| LinkedIn data | Apify actors `harvestapi/linkedin-company` and `harvestapi/linkedin-company-employees` |
| Emails and phones | EazyReach API |
| Output | Google Sheets API with a service account |

## Setup

Needs Python 3.10 or newer.

```bash
git clone https://github.com/atharrva01/lead_automation.git
cd lead_automation
pip install -r requirements.txt
```

Create a file named `.env` in the project folder:

```
GEMINI_API_KEY=
APIFY_TOKEN=
EAZYREACH_CLIENT_ID=
EAZYREACH_CLIENT_SECRET=
GOOGLE_SHEET_ID=
GOOGLE_SERVICE_ACCOUNT_FILE=service-account.json
```

For Google Sheets:

1. In Google Cloud, enable the Google Sheets API and create a service account.
2. Download its JSON key into the project folder as `service-account.json`.
3. Share your sheet with the service account's email address as **Editor**.
4. Put the sheet ID (the part of its URL after `/d/`) in `GOOGLE_SHEET_ID`.

Without the two Google settings, rows are saved to `data/test_sheet.csv`.

Then run:

```bash
python3 server.py
```

and open <http://localhost:8000>.

## Output

One row per contact, in a tab named `Contacts`:

| Company name | Recent trigger | POC name | Email | Contact number | Designation | Company size | Similar clients | Policy pointers | Priority | Email check | Status | Website |
|---|---|---|---|---|---|---|---|---|---|---|---|---|

Briefs go to a tab named `Briefs`, one row per company:

| Company name | Website | Recent trigger | Company size | LinkedIn page | Brief | Similar clients | Date | Policy pointers | Funding details | Priority |
|---|---|---|---|---|---|---|---|---|---|---|

"Similar clients" lists up to four existing clients that Gemini picks as most like the
company, chosen only from `private/clients.json` (kept out of git).

## Project layout

| File | Purpose |
|---|---|
| `server.py` | Web server, input checks and the workflow |
| `auth.py` | Email and password login when deployed |
| `research.py` | Website reading, Gemini and Apify calls |
| `rules.py` | Targeting rules and size ranges |
| `services.py` | EazyReach email and phone lookup |
| `clients.py` | Similar existing clients |
| `insights.py` | Policy pointers, funding details, priority |
| `poc.py` | Deciding who holds a target role |
| `sheets.py` | Google Sheets reading and writing |
| `inbox.py` | The New companies queue tab |
| `store.py` | Local storage and CSV fallback |
| `static/index.html` | The user interface |
| `test_app.py` | Automated tests |
| `render.yaml` | Render deployment settings |

To add a sheet column, add it at the end of `SHEET_COLUMNS` in `store.py`, include
its value in `write_rows` there. The sheet ranges follow the number of columns.

## Tests

```bash
python3 -m unittest -v
```

The tests use stand-ins for outside services, so they need no keys and spend no
credits.

## Deploy to Render (free)

1. On [Render](https://render.com), choose **New → Blueprint** and pick this
   repository. It reads `render.yaml`.
2. Fill in the values it asks for. `APP_EMAIL` and `APP_PASSWORD` are the only
   account that can sign in; use a long password, since the site is on the internet.
3. Under **Environment → Secret Files**, add `service-account.json` (the Google key
   file) and `clients.json` (from `private/`).
4. Deploy, open the `onrender.com` link and sign in.

On the free plan the app sleeps after 15 minutes without visits; the next visit
takes about a minute. Nothing is lost when it sleeps or redeploys: each company's
research is also kept in a hidden `_research` tab of the sheet and read back on start.

## Security

- Locally, the server listens only on your own machine and has no login.
- Deployed (when `APP_PASSWORD` is set), every page needs the one email and
  password. Wrong tries are slowed down and locked for 15 minutes after five
  misses. Sessions last a week; changing the password signs everyone out.
- API keys stay on the server and are excluded from git.
- Website fetching refuses private network addresses.
- Typed and scraped text is never treated as HTML or as a spreadsheet formula.

## Limitations

- LinkedIn results can be incomplete or out of date, so review them.
- Only the website's home page is read.
- Saving a company again overwrites hand edits to its rows.
- Earlier companies cannot be reopened in the interface.

## Responsible use

LinkedIn's terms restrict scraping, and contact details are personal data. Check
the terms and the privacy and outreach laws that apply to you before using this.

## Planned

- Use DeBounce and EazyReach for email validation and phone numbers.
- Deploy with a login for team access.
