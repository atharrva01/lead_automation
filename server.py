"""Run with: python3 server.py   then open http://localhost:8000

Locally it only answers on this computer. When APP_PASSWORD is set (as on Render) it
listens on all addresses, on the PORT the host gives, and asks for the password."""

import json
import os
import re
import threading
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlparse

import auth
import clients
import history
import inbox
import insights
import location
import research
import sales_poc
import rules
import services
import sheets
import store

PORT = int(os.environ.get("PORT", 8000))
PAGE = Path(__file__).parent / "static" / "index.html"


class UserError(Exception):
    """A problem with what was typed in; the message is shown on screen."""


def _text(data, key, label, required=False):
    value = str(data.get(key) or "").strip()
    if required and not value:
        raise UserError(f"{label} is required.")
    return value


def _url(value, label, domain=None):
    if not value:
        return ""
    if "://" not in value:
        value = "https://" + value
    parts = urlparse(value)
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or "." not in host:
        raise UserError(f"{label} is not a valid web address.")
    if domain and host != domain and not host.endswith("." + domain):
        raise UserError(f"{label} must be a {domain} address.")
    return value


def _employees(value):
    if value in (None, ""):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise UserError("Employee count must be a whole number.")
    if number < 1:
        raise UserError("Employee count must be at least 1.")
    return number


def _get_company(data):
    company = store.load_companies().get(str(data.get("id")))
    if not company:
        raise UserError("Company not found. Add it again.")
    return company


def _match_clients(company):
    """Similar existing clients and the policies that fit. A failure here never blocks
    the rest of the research."""
    try:
        company["similar_clients"] = clients.similar_clients(company)
        company["clients_note"] = "" if company["similar_clients"] else (
            "Choose an industry in Edit to see similar clients."
            if clients.industries() and not company.get("industry")
            else "No close match in your client list.")
    except research.ResearchError as error:
        company["similar_clients"] = []
        company["clients_note"] = f"Could not match clients: {error}"
    try:
        company["policies"] = insights.policy_pointers(company)
        company["policies_note"] = ""
    except research.ResearchError as error:
        company["policies"] = []
        company["policies_note"] = f"Could not pick policies: {error}"
    _rank(company)


def _rank(company):
    company["priority"], company["priority_why"] = insights.priority(company)


def _check_known(company):
    """Flag a company we already work with or already hold rows for."""
    company["is_client"] = clients.is_client(company["name"])
    try:
        company["already"] = store.already_have(company["name"], company.get("website", ""))
    except sheets.SheetError:
        company["already"] = {"contacts": 0, "brief_date": ""}
    company["history"] = _history(company["name"], company.get("website", ""))
    _assign(company)


def _assign(company):
    """Sales POC (from the sheet if they are in it, else by the rules) and ABM POC (from the
    sheet, else whoever is researching)."""
    company["sales_poc"] = sales_poc.suggest(company)
    from_sheet = sales_poc.existing_names(company, "abm_poc")
    if from_sheet:
        company["abm_poc"], company["abm_source"] = ", ".join(from_sheet), "sales sheet"
    elif company.get("abm_poc"):
        company["abm_source"] = "chosen"


def _history(name, website=""):
    """Earlier sales conversations with this company (a sheet read, no cost). A sheet that
    cannot be read never blocks research."""
    try:
        return history.lookup(name, website)
    except sheets.SheetError:
        return []


def _suggest(company):
    company["roles"] = rules.roles_for(company["employees"])
    company["suggestions"] = []
    company["search_note"] = ""
    # A new suggestion list means earlier approvals and contacts are out of date.
    company["contacts"] = []


def add_company(data):
    name = _text(data, "name", "Company name", required=True)
    website = _url(_text(data, "website", "Website", required=True), "Website")
    funded = bool(data.get("funded"))
    funding_round = _text(data, "round", "Funding round") if funded else ""
    source = _url(_text(data, "source", "Source link"), "Source link") if funded else ""
    trigger = "No recent funding"
    if funded:
        trigger = f"Funding, {funding_round}" if funding_round else "Funding"
    company = {"id": uuid.uuid4().hex, "name": name, "website": website,
               "trigger": trigger, "source": source}
    company.update(research.company_profile(name, website, clients.industries(), size=False))
    chosen = _text(data, "abm_poc", "ABM POC")
    if chosen in sales_poc.abm_team():
        company["abm_poc"] = chosen
    company["funding"] = insights.funding_details(name, source)
    _match_clients(company)
    _check_known(company)
    _suggest(company)
    store.save_company(company)
    return company


def set_abm(data):
    """Choose who is researching (the ABM POC) for a company not already in the sales sheet."""
    company = _get_company(data)
    name = _text(data, "abm_poc", "ABM POC", required=True)
    if name not in sales_poc.abm_team():
        raise UserError("That person is not in the ABM team list.")
    company["abm_poc"] = name
    _assign(company)
    store.save_company(company)
    if company.get("brief_saved"):  # keep the sheet row in step with who is researching
        save_brief({"id": company["id"]})
    return company


def update_profile(data):
    company = _get_company(data)
    description = _text(data, "description", "Description")
    if description != company["description"] or "similar_clients" not in company:
        company["description"] = description
        _match_clients(company)
    linkedin = _url(_text(data, "linkedin", "LinkedIn page"), "LinkedIn page", "linkedin.com")
    employees = _employees(data.get("employees"))
    # A newly pasted LinkedIn page with no size typed in: look the size up.
    if linkedin and linkedin != company["linkedin"] and employees is None:
        try:
            employees, company["size_note"] = research.company_size(linkedin, company["website"])
        except research.ResearchError as error:
            company["size_note"] = f"{error} Choose it yourself."
    linkedin_changed = linkedin != company["linkedin"]
    company["linkedin"] = linkedin
    industry = _text(data, "industry", "Industry")
    if industry and industry != company.get("industry"):
        if industry not in clients.industries():
            raise UserError("That industry is not in the client list.")
        company["industry"] = industry
        _match_clients(company)
    state = _text(data, "state", "State")
    if state and state != company.get("state"):
        if state not in location.STATES:
            raise UserError("That state is not one of the options.")
        company["state"], company["state_source"] = state, "chosen by you"
    if employees != company["employees"] or linkedin_changed:
        company["employees"] = employees
        _suggest(company)
    _rank(company)
    _assign(company)
    store.save_company(company)
    return company


def search_people(data):
    """Search LinkedIn for the roles. Each call uses Apify credit."""
    company = _get_company(data)
    if not company["linkedin"]:
        raise UserError("Add the LinkedIn page and save first.")
    if not company["roles"]:
        raise UserError("There are no target roles for this company size.")
    try:
        people = research.find_people(company["linkedin"], company["name"], company["roles"],
                                      company["employees"])
    except research.ResearchError as error:
        raise UserError(str(error))
    company["suggestions"] = people
    matched = sum(1 for p in people if p.get("role"))
    company["search_note"] = (
        f"Checked {len(people)} profiles: {matched} hold a target role. Open each before ticking."
        if people else "No one found at this company. Add people yourself.")
    company["contacts"] = []
    store.save_company(company)
    return company


LINKEDIN_PROFILE = re.compile(r"(?:https?://)?(?:[\w-]+\.)?linkedin\.com/in/[^\s,|;<>()]+", re.I)
PART_BREAK = re.compile(r"\s*[,|;\t]\s*|\s+[-\u2013\u2014]\s+")


def parse_people(data):
    """Turn pasted lines into people. Each line needs a name and a LinkedIn profile link."""
    lines = [line.strip() for line in str(data.get("text") or "").splitlines() if line.strip()]
    if not lines:
        raise UserError("Paste at least one person.")
    if len(lines) > 30:
        raise UserError("Add up to 30 people at a time.")
    people = []
    for number, line in enumerate(lines, 1):
        match = LINKEDIN_PROFILE.search(line)
        if not match:
            raise UserError(f"Line {number} has no LinkedIn profile link.")
        link = _url(match.group(0).rstrip(".,"), "LinkedIn link", "linkedin.com")
        rest = [p.strip() for p in PART_BREAK.split(line.replace(match.group(0), " ")) if p.strip()]
        if not rest:
            raise UserError(f"Line {number} has no name.")
        people.append({"name": rest[0][:100], "designation": ", ".join(rest[1:])[:150],
                       "linkedin": link, "note": "Added manually"})
    return {"people": people}


def get_contacts(data):
    """Look up contacts for the approved POCs only."""
    company = _get_company(data)
    approved = data.get("pocs")
    if not isinstance(approved, list) or not approved:
        raise UserError("Select or add at least one POC.")
    contacts = []
    for item in approved:
        if not isinstance(item, dict):
            raise UserError("A POC entry is not valid.")
        name = _text(item, "name", "POC name", required=True)
        din = str(item.get("din") or "").strip()
        if din and not (din.isdigit() and len(din) <= 8):
            raise UserError(f"The DIN for {name} is not valid.")
        linkedin = "" if din else _url(_text(item, "linkedin", "POC LinkedIn"), "POC LinkedIn",
                                       "linkedin.com")
        if not linkedin and not din:
            raise UserError(f"Add a LinkedIn link for {name}.")
        person = {"name": name, "linkedin": linkedin, "din": din,
                  "designation": _text(item, "designation", "Designation")}
        # Reuse an earlier result so the same person is not paid for twice.
        found = company.setdefault("found", {})
        cache_key = f"din|{din}" if din else f"eazyreach|{linkedin}"
        if cache_key not in found:
            try:
                found[cache_key] = (services.find_director_contact(din) if din
                                    else services.find_contact(person, company["website"]))
            except services.ContactError as error:
                raise UserError(str(error))
            store.save_company(company)
        person.update(found[cache_key])
        contacts.append(person)
    company["contacts"] = contacts
    store.save_company(company)
    return company


def save_to_sheet(data):
    company = _get_company(data)
    if not company["contacts"]:
        raise UserError("Find contacts before saving.")
    # The sheet has no status column, so doubtful emails are marked in the cell.
    rows = [{**c, "email": c["email"] + " (unconfirmed)"
             if c["status"].startswith("Unconfirmed") else c["email"]}
            for c in company["contacts"]]
    checks = company.setdefault("email_checks", {})
    for row in rows:
        email = row["email"].replace(" (unconfirmed)", "")
        if "@" in email and email not in checks:
            try:
                checks[email] = services.check_email(email)
            except services.ContactError as error:
                raise UserError(f"{error} Nothing was saved.")
        row["email_check"] = checks.get(email, "")
    store.save_company(company)
    where = store.write_rows(company["name"], company["trigger"], rows,
                                rules.size_label(company["employees"]),
                                ", ".join(company.get("similar_clients") or []),
                                insights.policies_text(company.get("policies") or []),
                                company.get("priority", ""), company.get("website", ""),
                                company.get("abm_poc", ""), sales_poc_text(company))
    if company.get("inbox_row"):
        try:
            inbox.mark(company["name"], f"Saved {len(rows)} contact(s), {inbox.today()}",
                       company["inbox_row"])
        except sheets.SheetError:
            pass  # the contacts are saved; a missed status update is not worth an error
    return {"saved": len(rows), "location": where,
            "tab": sheets.TAB if sheets.configured() else ""}


def sales_poc_text(company):
    """ "Dhruvil Morakhiya (Liability); Manoj Jha (West)" for the sheet. A company already
    in the sales sheet keeps the name written there."""
    plan = company.get("sales_poc") or {}
    # Assigning a Sales POC to a new company happens later, when outreach reaches SAL.
    return ", ".join(plan["existing"]) if plan.get("existing") else ""


def save_brief(data):
    """Save the company as a brief: no people or contacts, just who they are and which of
    our clients are like them."""
    company = _get_company(data)
    # Whatever was found is saved, even a thin brief, so every lookup and who ran it is on record.
    values = [company["name"], company["website"], company["trigger"],
              rules.size_label(company["employees"]), company["linkedin"],
              company["description"], ", ".join(company.get("similar_clients") or []),
              inbox.today(), insights.policies_text(company.get("policies") or []),
              company.get("funding", ""), company.get("priority", ""),
              ", ".join(x for x in (company.get("city"), company.get("state")) if x) or "NA",
              sales_poc_text(company), company.get("abm_poc", "")]
    where = store.write_brief(values)
    company["brief_saved"] = True
    store.save_company(company)
    if company.get("inbox_row"):
        try:
            inbox.mark(company["name"], f"Saved as brief, {inbox.today()}", company["inbox_row"])
        except sheets.SheetError:
            pass  # the brief is saved; a missed status update is not worth an error
    return {"saved": 1, "location": where,
            "tab": store.BRIEFS_TAB if sheets.configured() else ""}


def _plain(text):
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


def _employees_from_label(label):
    """ "11–50 employees" -> 11 (the rules use the bottom of the range)."""
    digits = re.match(r"\s*([\d,]+)", str(label or ""))
    return int(digits.group(1).replace(",", "")) if digits else None


def _from_rows(name, brief, people):
    """Rebuild a company from what the sheet holds, so nothing has to be researched."""
    b = (lambda col: brief[store.BRIEF_COLUMNS.index(col)]) if brief else (lambda col: "")
    p0 = people[0] if people else None
    c = (lambda col: p0[store.SHEET_COLUMNS.index(col)]) if p0 else (lambda col: "")
    policies = insights.parse_policies_text(b("Policy pointers") or c("Policy pointers"))
    employees = _employees_from_label(b("Company size") or c("Company size"))
    similar = b("Similar clients") or c("Similar clients")
    company = {"id": uuid.uuid4().hex, "name": name, "website": b("Website") or c("Website"),
               "trigger": b("Recent trigger") or c("Recent trigger") or "No recent funding",
               "source": "", "description": b("Brief"), "linkedin": b("LinkedIn page"),
               "employees": employees, "size_note": "", "warning": "", "cin": "",
               "similar_clients": [x.strip() for x in similar.split(",") if x.strip()],
               "clients_note": "", "policies": policies, "policies_note": "",
               "funding": b("Funding details"), "priority": b("Priority") or c("Priority"),
               "state": "" if b("Location") == "NA" else b("Location").split(", ")[-1],
               "city": b("Location").split(", ")[0] if ", " in b("Location") else "",
               "state_source": "saved brief" if b("Location") not in ("", "NA") else "", "abm_poc": b("ABM POC")}
    if company["priority"]:
        company["priority_why"] = insights.priority(company)[1]
    else:
        _rank(company)
    _suggest(company)
    return company


def check_company(data):
    """What we already know about a company, from the client list, the sheet and earlier
    research, so it is not researched (or paid for) twice."""
    name = _text(data, "name", "Company name", required=True)
    website = _text(data, "website", "Website")
    domain = store.domain(website)
    client = clients.client_info(name)
    if client:  # step 1: already our client, nothing else to look up
        return {"known": True, "stage": "client", "client": client, "company": None,
                "history": [], "brief_date": "", "contacts": 0}
    site, bsite = store.SHEET_COLUMNS.index("Website"), store.BRIEF_COLUMNS.index("Website")
    try:
        people = [r for r in store.read_sheet()
                  if r and store.same_company(r[0], r[site], name, website)]
        brief = next((r for r in reversed(store.read_briefs())
                      if r and store.same_company(r[0], r[bsite], name, website)), None)
    except sheets.SheetError as error:
        raise UserError(str(error))
    stored = [c for c in store.load_companies().values()
              if _plain(c.get("name")) == _plain(name)
              or (domain and store.domain(c.get("website")) == domain)]
    past = _history(name, website)
    if not (people or brief or stored or past):
        return {"known": False, "stage": "new"}
    company = None
    if stored:
        company = stored[-1]
    elif brief or people:
        company = _from_rows(brief[0] if brief else people[0][0], brief, people)
    if company is not None:
        if people:
            col = store.SHEET_COLUMNS.index
            company["contacts"] = [{
                "name": r[col("POC name")], "designation": r[col("Designation")],
                "email": r[col("Email")].replace(" (unconfirmed)", ""),
                "phone": r[col("Contact number")],
                "status": "Found" if "@" in r[col("Email")] else "Not found",
                "follow_up": r[col("Status")], "linkedin": "", "din": ""} for r in people]
        # Already read above; no need to read the sheet again.
        company["is_client"] = client["name"] if client else ""
        company["already"] = {"contacts": len(people),
                              "brief_date": brief[store.BRIEF_COLUMNS.index("Date")] if brief else ""}
        company["saved_brief"] = bool(brief)
        company["history"] = past
        _assign(company)
        store.save_company(company)
    return {"known": True, "stage": "contacted" if past else "researched",
            "client": client, "company": company, "history": past,
            "brief_date": brief[store.BRIEF_COLUMNS.index("Date")] if brief else "",
            "contacts": len(people)}


def find_directors(data):
    """Directors from the company's CIN (found on its website, or typed in)."""
    company = _get_company(data)
    cin = (_text(data, "cin", "CIN") or company.get("cin") or "").upper().strip()
    if not research.CIN.fullmatch(cin):
        raise UserError("Enter the company's 21-character CIN (it is usually in the website footer).")
    try:
        directors = services.find_directors(cin)
    except services.ContactError as error:
        raise UserError(str(error))
    company["cin"] = cin
    company["directors"] = [{"name": d["name"], "designation": d["designation"], "din": d["din"],
                             "linkedin": "", "role": "Director", "note": "",
                             "reason": f"Listed director (DIN {d['din']})"} for d in directors]
    store.save_company(company)
    if not directors:
        raise UserError("No directors found for this CIN.")
    return company


def set_status(data):
    status = _text(data, "status", "Status")
    try:
        ok = store.set_status(_text(data, "company", "Company", required=True),
                              _text(data, "person", "Person", required=True), status)
    except ValueError:
        raise UserError("That status is not one of the options.")
    if not ok:
        raise UserError("That row is no longer in the sheet. Refresh and try again.")
    return {"ok": True}


def open_company(data):
    """The most recent research saved here for a company name, to view or continue."""
    name = _text(data, "name", "Company", required=True).lower()
    matches = [c for c in store.load_companies().values() if c.get("name", "").lower() == name]
    if not matches:
        raise UserError("This company's research is not stored on this server any more "
                        "(the free host forgets it on restart). Look it up again.")
    company = matches[-1]
    _check_known(company)
    return company


def slack_summary(_data):
    """Post a short summary of the saved leads to Slack."""
    hook = research.setting("SLACK_WEBHOOK_URL")
    if not hook.startswith("https://hooks.slack.com/"):
        raise UserError("Add SLACK_WEBHOOK_URL (a Slack incoming webhook) to the settings first.")
    rows = store.read_sheet()
    briefs = store.read_briefs()
    today = inbox.today()
    col = store.SHEET_COLUMNS.index
    companies = {r[0] for r in rows}
    statuses = {}
    for r in rows:
        statuses[r[col("Status")] or "Not contacted"] = statuses.get(r[col("Status")] or "Not contacted", 0) + 1
    high = sorted({r[0] for r in rows if r[col("Priority")] == "High"} |
                  {b[0] for b in briefs if b[store.BRIEF_COLUMNS.index("Priority")] == "High"})
    lines = [f"*Bima Bridge summary, {today}*",
             f"• Contacts: {len(rows)} people at {len(companies)} companies "
             f"({sum(1 for r in rows if '@' in r[col('Email')])} with email)",
             f"• Briefs: {len(briefs)} saved, "
             f"{sum(1 for b in briefs if b[store.BRIEF_COLUMNS.index('Date')] == today)} today",
             "• Follow-up: " + ", ".join(f"{k} {v}" for k, v in sorted(statuses.items()))]
    if high:
        lines.append("• High priority: " + ", ".join(high[:10]))
    body = json.dumps({"text": "\n".join(lines)}).encode()
    request = urllib.request.Request(hook, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=20):
            pass
    except (OSError, ValueError):
        raise UserError("Slack did not accept the message. Check the webhook link.")
    return {"sent": True}


def inbox_status(_data=None):
    items = inbox.pending()
    return {"pending": len(items), "next": items[0]["name"] if items else "",
            "website": items[0]["website"] if items else "",
            "tab": inbox.TAB, "link": inbox.link()}


def inbox_next(_data):
    """Research the oldest company waiting in the inbox tab."""
    items = inbox.pending()
    if not items:
        raise UserError(f"The inbox is empty. Add companies to the '{inbox.TAB}' tab.")
    item = items[0]
    try:
        company = add_company({"name": item["name"], "website": item["website"],
                               "funded": bool(item["round"] or item["source"]),
                               "round": item["round"], "source": item["source"]})
    except UserError as error:
        inbox.mark(item["name"], f"Skipped: {error}", item["row"])
        raise UserError(f"Skipped {item['name']}: {error} Fix the row and clear its Status to retry.")
    company["inbox_row"] = item["row"]
    store.save_company(company)
    inbox.mark(item["name"], f"Researched {inbox.today()}", item["row"])
    return {**company, "inbox_left": len(items) - 1}


def inbox_done(_data):
    """The next inbox company has been looked up: mark its row so it is not offered again."""
    items = inbox.pending()
    if items:
        inbox.mark(items[0]["name"], f"Checked {inbox.today()}", items[0]["row"])
    return {"pending": max(len(items) - 1, 0)}


ACTIONS = {
    "/api/inbox/done": inbox_done,
    "/api/company": add_company,
    "/api/profile": update_profile,
    "/api/people": search_people,
    "/api/people/parse": parse_people,
    "/api/contacts": get_contacts,
    "/api/save": save_to_sheet,
    "/api/brief/save": save_brief,
    "/api/directors": find_directors,
    "/api/check": check_company,
    "/api/status": set_status,
    "/api/abm": set_abm,
    "/api/company/open": open_company,
    "/api/slack/summary": slack_summary,
    "/api/inbox/next": inbox_next,
}


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, content_type="application/json", headers=()):
        payload = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        # "same-origin" (not "no-referrer") so browsers send a real Origin on our own
        # form posts; with no-referrer they send "Origin: null" and sign-in is refused.
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(payload)

    def _redirect(self, where, headers=()):
        self._send(303, b"", "text/plain", [("Location", where), *headers])

    def _allowed_host(self):
        if auth.enabled():
            return True  # online: the password protects it instead
        # Refuse requests that reach this machine under another site's name.
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("localhost", "127.0.0.1")

    def _same_origin(self):
        # Browsers send Origin on POSTs; refuse ones coming from other websites.
        origin = self.headers.get("Origin")
        if origin == "null":
            # Some browsers hide the origin; trust their own same-site marker instead.
            return self.headers.get("Sec-Fetch-Site") == "same-origin"
        return not origin or urlparse(origin).netloc == self.headers.get("Host")

    def _signed_in(self):
        if not auth.enabled():
            return True
        cookie = SimpleCookie(self.headers.get("Cookie") or "")
        return COOKIE_NAME in cookie and auth.valid_session(cookie[COOKIE_NAME].value)

    def _client_ip(self):
        forwarded = self.headers.get("X-Forwarded-For")
        return forwarded.split(",")[0].strip() if forwarded else self.client_address[0]

    def _cookie(self, value, max_age):
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
        return ("Set-Cookie", f"{COOKIE_NAME}={value}; Max-Age={max_age}; Path=/; "
                              f"HttpOnly; SameSite=Strict{secure}")

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/healthz":
            return self._send(200, {"ok": True})
        if not self._allowed_host():
            return self._send(403, {"error": "Forbidden"})
        if path == "/login":
            if not auth.enabled() or self._signed_in():
                return self._redirect("/")
            return self._send(200, auth.login_page(), "text/html")
        if not self._signed_in():
            if path.startswith("/api/"):
                return self._send(401, {"error": "Please sign in again."})
            return self._redirect("/login")
        if path == "/":
            return self._send(200, PAGE.read_bytes(), "text/html")
        if path == "/api/team":
            return self._send(200, {"abm": sales_poc.abm_team(), "industries": clients.industries()})
        if path == "/api/inbox":
            try:
                return self._send(200, inbox_status())
            except sheets.SheetError as error:
                return self._send(502, {"error": str(error)})
        if path == "/api/briefs":
            try:
                rows = store.read_briefs()
            except sheets.SheetError as error:
                return self._send(502, {"error": str(error)})
            return self._send(200, {"columns": store.BRIEF_COLUMNS, "rows": rows})
        if path == "/api/sheet":
            try:
                rows = store.read_sheet()
            except sheets.SheetError as error:
                return self._send(502, {"error": str(error)})
            return self._send(200, {"columns": store.SHEET_COLUMNS, "rows": rows,
                                    "login": auth.enabled()})
        self._send(404, {"error": "Not found"})

    def _login(self):
        if not auth.enabled():
            return self._redirect("/")
        length = min(int(self.headers.get("Content-Length", 0)), 4096)
        form = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        field = lambda name: (form.get(name) or [""])[0]
        if auth.check_login(self._client_ip(), field("email"), field("password")):
            return self._redirect("/", [self._cookie(auth.new_session(), auth.WEEK)])
        message = ("Too many wrong tries. Wait 15 minutes." if auth.locked(self._client_ip())
                   else "Wrong email or password.")
        self._send(401, auth.login_page(message), "text/html")

    def do_POST(self):
        path = urlparse(self.path).path
        if not self._allowed_host() or not self._same_origin():
            return self._send(403, {"error": "Forbidden"})
        if path == "/login":
            return self._login()
        if path == "/logout":
            return self._redirect("/login", [self._cookie("", 0)])
        if not self._signed_in():
            return self._send(401, {"error": "Please sign in again."})
        # Requiring JSON stops other websites from posting forms to this app.
        if self.headers.get_content_type() != "application/json":
            return self._send(403, {"error": "Forbidden"})
        action = ACTIONS.get(path)
        if not action:
            return self._send(404, {"error": "Not found"})
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            if not isinstance(data, dict):
                raise ValueError
            self._send(200, action(data))
        except (UserError, sheets.SheetError) as error:
            self._send(400, {"error": str(error)})
        except ValueError:
            self._send(400, {"error": "The request could not be read."})
        finally:
            # Copy changed research to the hidden sheet tab without making the page wait.
            threading.Thread(target=_save_research, daemon=True).start()


COOKIE_NAME = auth.COOKIE


def _save_research():
    try:
        store.flush()
    except sheets.SheetError as error:
        print(f"Could not save research to the sheet (will retry): {error}")


def main():
    online = auth.enabled()
    if online and not auth.email():
        raise SystemExit("Set APP_EMAIL as well as APP_PASSWORD.")
    host = "0.0.0.0" if online else "127.0.0.1"
    server = ThreadingHTTPServer((host, PORT), Handler)
    if online:
        print(f"Listening on port {PORT}, password login on.")
    else:
        print(f"Open http://localhost:{PORT}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
