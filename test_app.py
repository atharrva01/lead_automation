import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import auth
import clients
import insights
import poc
import inbox
import research
import rules
import server
import services
import sheets
import store


REAL_SIMILAR = clients.similar_clients
REAL_POLICIES = insights.policy_pointers


class AppTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        original = store.DATA_DIR
        store.DATA_DIR = Path(temp.name)
        self.addCleanup(setattr, store, "DATA_DIR", original)
        # No internet in tests, and never touch the real sheet.
        offline = mock.patch.object(sheets, "configured", return_value=False)
        offline.start()
        self.addCleanup(offline.stop)
        fake = mock.patch.object(research, "company_profile", return_value={
            "description": "d", "linkedin": "https://www.linkedin.com/company/acme/",
            "employees": 30, "warning": ""})
        fake.start()
        self.addCleanup(fake.stop)
        found = [{"name": "Found Person", "designation": "Founder",
                  "linkedin": "https://www.linkedin.com/in/found", "note": ""}]
        match = mock.patch.object(clients, "similar_clients", return_value=["Alpha", "Beta"])
        match.start()
        self.addCleanup(match.stop)
        policies = mock.patch.object(insights, "policy_pointers", return_value=[
            {"policy": "Cyber", "why": "holds customer data"}, {"policy": "Fire", "why": "stock"}])
        policies.start()
        self.addCleanup(policies.stop)
        checks = mock.patch.object(services, "check_email", return_value="Safe to send")
        checks.start()
        self.addCleanup(checks.stop)
        people = mock.patch.object(research, "find_people", return_value=found)
        people.start()
        self.addCleanup(people.stop)
        contact = mock.patch.object(services, "find_contact", return_value={
            "email": "a@example.com", "phone": "Not available", "status": "Unconfirmed (score 50)"})
        self.lookup = contact.start()
        self.addCleanup(contact.stop)

    def add(self, **extra):
        company = server.add_company({"name": "Acme", "website": "acme.com", **extra})
        return server.search_people({"id": company["id"]})

    def test_rule_boundaries(self):
        self.assertEqual(rules.roles_for(10), ["Founder", "Co-founder"])
        self.assertIn("CEO", rules.roles_for(11))
        self.assertIn("CFO", rules.roles_for(51))
        self.assertIn("Finance Controller", rules.roles_for(999))
        self.assertEqual(rules.roles_for(1000), [])
        self.assertEqual(rules.roles_for(None), [])

    def test_full_flow_writes_approved_people_only(self):
        company = self.add(funded=True, round="Series A", source="news.example.com/a")
        chosen = company["suggestions"][0]
        own = {"name": "Own Person", "designation": "CFO",
               "linkedin": "linkedin.com/in/own-person"}
        server.get_contacts({"id": company["id"], "pocs": [chosen, own]})
        server.save_to_sheet({"id": company["id"]})
        server.save_to_sheet({"id": company["id"]})  # saving twice must not duplicate
        rows = store.read_sheet()
        self.assertEqual([r[2] for r in rows], [chosen["name"], "Own Person"])
        self.assertEqual(rows[0][1], "Funding, Series A")
        self.assertEqual(rows[0][6], "11–50 employees")

    def test_size_change_clears_old_contacts(self):
        company = self.add()
        server.get_contacts({"id": company["id"], "pocs": company["suggestions"][:1]})
        updated = server.update_profile(
            {"id": company["id"], "linkedin": company["linkedin"], "employees": "2000"})
        self.assertEqual(updated["suggestions"], [])
        with self.assertRaises(server.UserError):
            server.save_to_sheet({"id": company["id"]})

    def test_bad_input_is_refused(self):
        company = self.add()
        for pocs in ([], [{"name": "No Link"}],
                     [{"name": "X", "linkedin": "https://evillinkedin.com/in/x"}]):
            with self.assertRaises(server.UserError):
                server.get_contacts({"id": company["id"], "pocs": pocs})
        with self.assertRaises(server.UserError):
            server.add_company({"name": "Acme", "website": "not a site"})

    def test_formulas_are_neutralised(self):
        store.write_rows("=1+1", "Funding", [
            {"name": "@x", "email": "a@example.com", "phone": "+91", "designation": "CFO"}])
        row = store.read_sheet()[0]
        self.assertEqual((row[0], row[2], row[4]), ("'=1+1", "'@x", "'+91"))

    def test_linkedin_link_and_private_addresses(self):
        links = ["https://linkedin.com.evil.com/company/x",
                 "https://in.linkedin.com/company/acme/about?x=1"]
        self.assertEqual(research.linkedin_company_link(links),
                         "https://www.linkedin.com/company/acme/")
        for url in ("http://127.0.0.1/", "http://192.168.1.1/", "file:///etc/passwd"):
            with self.assertRaises(research.ResearchError):
                research.read_website(url)

    def test_company_size_reading(self):
        item = {"employeeCountRange": {"start": 501, "end": 1000},
                "employeeCount": 2848, "website": "http://www.acme.com"}
        employees, note = research.read_size(item, "https://acme.com")
        self.assertEqual(employees, 501)
        self.assertTrue(rules.roles_for(employees))
        self.assertIn("2,848", note)
        self.assertNotIn("Check the LinkedIn page", note)
        self.assertIn("Check the LinkedIn page",
                      research.read_size(item, "https://other.com")[1])
        self.assertIsNone(research.read_size({}, "https://acme.com")[0])

    def test_brief_is_saved_without_contacts(self):
        company = server.add_company({"name": "Acme", "website": "acme.com"})
        result = server.save_brief({"id": company["id"]})
        self.assertEqual(result["saved"], 1)
        server.save_brief({"id": company["id"]})  # saving again replaces, not duplicates
        rows = store.read_briefs()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "Acme")
        self.assertEqual(rows[0][5], "d")  # the description
        self.assertEqual(rows[0][6], "Alpha, Beta")  # similar clients
        self.assertEqual(store.read_sheet(), [])  # nothing went to the contacts tab

    def test_policy_pointers_only_use_our_policies(self):
        answer = json.dumps([{"policy": "cyber", "why": "Stores card data"},
                             {"policy": "Pet Insurance", "why": "made up"},
                             {"policy": "Directors and Officers", "why": "New board after funding"},
                             {"policy": "Cyber", "why": "duplicate"}])
        with mock.patch.object(research, "generate", return_value=answer):
            picked = REAL_POLICIES({"name": "Acme", "description": "Payments app", "trigger": "Funding"})
        self.assertEqual([p["policy"] for p in picked], ["Cyber", "Directors and Officers"])
        self.assertEqual(insights.policies_text(picked),
                         "Cyber: Stores card data; Directors and Officers: New board after funding")

    def test_priority(self):
        high = insights.priority({"trigger": "Funding, Series A", "employees": 40,
                                  "similar_clients": ["A", "B"], "policies": [1, 2, 3]})
        low = insights.priority({"trigger": "No recent funding", "employees": None})
        self.assertEqual(high[0], "High")
        self.assertIn("raised funding recently", high[1])
        self.assertEqual(low[0], "Low")

    def test_brief_has_policies_priority_and_known_flags(self):
        first = server.add_company({"name": "Acme", "website": "acme.com"})
        self.assertEqual(first["already"], {"contacts": 0, "brief_date": ""})
        server.save_brief({"id": first["id"]})
        row = store.read_briefs()[0]
        col = store.BRIEF_COLUMNS.index
        self.assertEqual(row[col("Policy pointers")], "Cyber: holds customer data; Fire: stock")
        self.assertIn(row[col("Priority")], ("High", "Medium", "Low"))
        again = server.add_company({"name": "ACME", "website": "acme.com"})
        self.assertTrue(again["already"]["brief_date"])

    def test_status_is_kept_when_contacts_are_saved_again(self):
        company = self.add()
        server.get_contacts({"id": company["id"], "pocs": company["suggestions"]})
        server.save_to_sheet({"id": company["id"]})
        server.set_status({"company": "Acme", "person": "Found Person", "status": "Replied"})
        server.save_to_sheet({"id": company["id"]})
        row = store.read_sheet()[0]
        col = store.SHEET_COLUMNS.index
        self.assertEqual((row[col("Status")], row[col("Email check")]), ("Replied", "Safe to send"))
        with self.assertRaises(server.UserError):
            server.set_status({"company": "Acme", "person": "Found Person", "status": "Bogus"})

    def test_directors_by_cin(self):
        company = self.add()
        with self.assertRaises(server.UserError):
            server.find_directors({"id": company["id"], "cin": "not-a-cin"})
        directors = [{"name": "ASHA RAO", "din": "00012345", "designation": "Director"}]
        with mock.patch.object(services, "find_directors", return_value=directors):
            result = server.find_directors({"id": company["id"], "cin": "u72900ka2015ptc082988"})
        person = result["directors"][0]
        self.assertEqual((person["name"], person["din"]), ("ASHA RAO", "00012345"))
        with mock.patch.object(services, "find_director_contact",
                               return_value={"email": "asha@acme.com", "status": "Found", "phone": "+91"}) as look:
            out = server.get_contacts({"id": company["id"], "pocs": [person]})
        look.assert_called_once_with("00012345")
        self.assertEqual(out["contacts"][0]["email"], "asha@acme.com")

    def test_eazyreach_director_parsing(self):
        settings = {"EAZYREACH_CLIENT_ID": "id", "EAZYREACH_CLIENT_SECRET": "s"}
        services._token.update(value="", expires=0)
        sent = []

        def fake_post(path, body, token=None):
            sent.append((path, body))
            if path.endswith("createAuthToken/"):
                return {"authToken": "t"}
            if path.endswith("cin-directors"):
                return {"directors": [{"din": "00012345", "name": "ASHA RAO", "designation": "Director"},
                                      {"din": "", "name": "No Din"}]}
            if path.endswith("din-emails"):
                return {"emails": ["asha@acme.com"]}
            return {"phones": ["+919900011122"]}

        with mock.patch.object(research, "setting", settings.get), \
                mock.patch.object(services, "_post", fake_post):
            self.assertEqual(services.find_directors("U72900KA2015PTC082988"),
                             [{"name": "Asha Rao", "din": "00012345", "designation": "Director"}])
            contact = services.find_director_contact("00012345")
        self.assertEqual(contact, {"email": "asha@acme.com", "status": "Found", "phone": "+919900011122"})
        self.assertIn(("/b2b/din-emails", {"din_number": 12345}), sent)  # leading zeros dropped

    def test_cin_on_website(self):
        self.assertEqual(research.find_cin("CIN: u72900ka2015ptc082988 | Office"), "U72900KA2015PTC082988")
        self.assertEqual(research.find_cin("nothing"), "")

    def test_known_companies_are_not_researched_again(self):
        self.assertEqual(server.check_company({"name": "Nobody Ltd", "website": "nobody.in"}),
                         {"known": False})
        first = server.add_company({"name": "Acme", "website": "acme.com"})
        server.save_brief({"id": first["id"]})
        store.DATA_DIR.joinpath("companies.json").unlink()  # as after a restart on Render
        with mock.patch.object(research, "company_profile") as research_call:
            known = server.check_company({"name": "ACME", "website": "acme.com"})
        research_call.assert_not_called()
        company = known["company"]
        self.assertTrue(known["known"] and known["brief_date"])
        self.assertEqual(company["similar_clients"], ["Alpha", "Beta"])
        self.assertEqual(company["policies"][0], {"policy": "Cyber", "why": "holds customer data"})
        self.assertEqual(company["employees"], 11)  # from "11–50 employees"
        server.get_contacts({"id": company["id"], "pocs": [
            {"name": "P One", "linkedin": "https://www.linkedin.com/in/p1", "designation": "CEO"}]})
        server.save_to_sheet({"id": company["id"]})
        server.set_status({"company": "Acme", "person": "P One", "status": "Meeting"})
        again = server.check_company({"name": "acme", "website": ""})
        self.assertEqual(again["contacts"], 1)
        self.assertEqual(again["company"]["contacts"][0]["follow_up"], "Meeting")

    def test_our_clients_are_recognised(self):
        with mock.patch.object(clients, "client_info", return_value={"name": "Wrogn", "sector": "Retail"}):
            known = server.check_company({"name": "WROGN PRIVATE LIMITED", "website": ""})
        self.assertEqual(known["client"], {"name": "Wrogn", "sector": "Retail"})
        self.assertIsNone(known["company"])

    def test_same_company_under_another_name_is_found_by_website(self):
        first = server.add_company({"name": "Happi Planet", "website": "https://www.happi-planet.com/"})
        server.save_brief({"id": first["id"]})
        store.DATA_DIR.joinpath("companies.json").unlink()  # forget the research, as after a restart
        known = server.check_company({"name": "HappiPlanet Pvt Ltd", "website": "happi-planet.com"})
        self.assertTrue(known["known"])
        self.assertEqual(known["company"]["name"], "Happi Planet")
        other = server.check_company({"name": "Different Co", "website": "different.com"})
        self.assertFalse(other["known"])

    def test_research_survives_a_restart_through_the_sheet(self):
        tab = [list(store.RESEARCH_COLUMNS)]  # a stand-in for the hidden sheet tab
        fakes = {
            "configured": lambda: True,
            "read_tab": lambda name, columns: [list(r) + [""] * (len(columns) - len(r)) for r in tab],
            "hide_tab": lambda name: None,
            "put_row": lambda name, row, values: tab.__setitem__(row, list(values)),
            "append_rows": lambda name, rows: tab.extend(list(r) for r in rows),
            "read_rows": lambda *a, **k: [],
        }
        patches = [mock.patch.object(sheets, k, v) for k, v in fakes.items()]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        hydrated = mock.patch.object(store, "_hydrated", True)
        hydrated.start()
        self.addCleanup(hydrated.stop)
        company = server.add_company({"name": "Acme", "website": "acme.com"})
        store.flush()
        company["description"] = "changed"
        store.save_company(company)
        store.flush()
        self.assertEqual(len(tab), 2)  # updated in place, not added twice
        self.assertEqual(tab[1][1], "Acme")
        store.DATA_DIR.joinpath("companies.json").unlink()  # restart: local memory is gone
        store._hydrated = False
        back = store.load_companies()[company["id"]]
        self.assertEqual(back["description"], "changed")
        self.assertEqual(back["policies"], company["policies"])
        big = {"id": "x", "suggestions": [{"note": os.urandom(40000).hex()}] * 3}
        self.assertLessEqual(len(store._encode(big)), len(store.RESEARCH_COLUMNS) - 4)

    def test_role_rules(self):
        roles = ["Founder", "Co-founder", "CEO", "Finance Manager"]
        expected = {
            "Co-Founder & CEO": "Co-founder", "Founder & CEO": "Founder",
            "Chief Executive Officer": "CEO", "Managing Director": "CEO",
            "Manager - Finance": "Finance Manager", "Senior Manager, Finance": "Finance Manager",
            "Finance & Accounts Manager": "Finance Manager",
            "Founder @Acme | Ex-McKinsey": "Founder",
            "Founder's Office": "", "Founders Office - Strategy": "", "Founding Engineer": "",
            "Ex-Founder, now Advisor": "", "Executive Assistant to the CEO": "",
            "Key Accounts Manager": "", "Chief of Staff to the CEO": "",
        }
        for title, role in expected.items():
            self.assertEqual(poc.role_in(title, roles), role, title)
        self.assertEqual(poc.role_in("Chief Financial Officer", ["CFO", "Finance Head"]), "CFO")

    def profile(self, first, position, employer="Acme", description="", headline="", end=None):
        return {"firstName": first, "lastName": "X", "linkedinUrl": f"https://www.linkedin.com/in/{first}",
                "headline": headline, "about": "",
                "experience": [{"position": position, "companyName": employer,
                                "description": description, "endDate": end}]}

    def test_roles_found_beyond_the_title(self):
        roles = ["Founder", "CEO"]
        items = [
            self.profile("a", "Building Acme", description="Founded Acme in 2019. Hiring."),
            self.profile("b", "Product", headline="Co-founder at Acme | Ex-Google"),
            self.profile("c", "CEO", employer="Elsewhere"),
            self.profile("d", "CEO", end={"text": "Mar 2021"}),  # past job only
            self.profile("e", "Founder's Office"),
            self.profile("a", "duplicate"),
        ]
        with mock.patch.object(poc, "gemini_check", side_effect=research.ResearchError("x")):
            people = {p["name"]: p for p in poc.classify(items, "Acme Inc", roles)}
        self.assertEqual(len(people), 5)
        self.assertEqual(people["b X"]["role"], "Founder")
        self.assertIn("headline", people["b X"]["note"])
        self.assertEqual(people["a X"]["role"], "")  # "Founded" is not a wording; Gemini judges it
        self.assertIn("Elsewhere", people["c X"]["note"])
        self.assertIn("unknown", people["d X"]["note"])
        self.assertEqual(people["e X"]["role"], "")

    def test_gemini_has_the_final_say(self):
        items = [self.profile("a", "Building Acme", description="Founded Acme in 2019."),
                 self.profile("b", "Founder's Office")]
        answer = json.dumps([{"index": 0, "role": "founder", "reason": "Founded the company"},
                             {"index": 1, "role": "Invented Role", "reason": "Staff in founder office"}])
        with mock.patch.object(research, "generate", return_value=answer):
            people = poc.classify(items, "Acme", ["Founder", "CEO"])
        self.assertEqual((people[0]["name"], people[0]["role"]), ("a X", "Founder"))
        self.assertEqual(people[1]["role"], "")
        self.assertIn("founder office", people[1]["note"])

    def test_people_searches(self):
        self.assertEqual(research.people_searches(["Founder"], 8), [{"maxItems": 10}])
        self.assertEqual(research.people_searches(["Founder"], None), [{"maxItems": 10}])
        big = research.people_searches(["CFO", "Finance Manager"], 120)
        self.assertEqual(len(big), 1)  # one search per click keeps the cost down
        self.assertIn("Chief Financial Officer", big[0]["jobTitles"])
        self.assertIn("Manager Finance", big[0]["jobTitles"])

    def test_short_format_profiles(self):
        item = {"firstName": "a", "lastName": "X", "linkedinUrl": "https://www.linkedin.com/in/a",
                "summary": "I run Acme.",
                "currentPositions": [{"title": "Manager - Finance", "companyName": "Acme",
                                      "current": True}]}
        with mock.patch.object(poc, "gemini_check", side_effect=research.ResearchError("x")):
            person = poc.classify([item], "Acme", ["Finance Manager"])[0]
        self.assertEqual((person["role"], person["note"]), ("Finance Manager", ""))

    def test_contacts_are_looked_up_once_and_marked(self):
        company = self.add()
        for _ in range(2):
            server.get_contacts({"id": company["id"], "pocs": company["suggestions"]})
        self.assertEqual(self.lookup.call_count, 1)
        server.save_to_sheet({"id": company["id"]})
        self.assertEqual(store.read_sheet()[0][3], "a@example.com (unconfirmed)")

    def test_similar_clients_only_come_from_the_list(self):
        pool = {"Retail": ["Alpha", "Beta", "Acme"], "Tech": ["Gamma", "Delta", "Eps"]}
        answer = json.dumps({"sector": "Retail", "clients": [
            "alpha", "Invented Co", "Gamma", "Alpha", "Acme", "Delta", "Eps"]})
        with mock.patch.object(clients, "_pool", return_value=pool), \
                mock.patch.object(research, "generate", return_value=answer):
            result = REAL_SIMILAR({"name": "Zed", "website": "z.com"})
        self.assertEqual(result, ["Alpha", "Gamma", "Acme", "Delta"])  # known names, max 4

    def test_client_pool_leaves_out_the_prospect(self):
        data = {"sectors": {"Retail": ["Bliss Club", "Beta"]}, "aliases": {"Bliss Club": ["Blissclub"]}}
        with mock.patch.object(clients.Path, "read_text", return_value=json.dumps(data)):
            self.assertEqual(clients._pool("BlissClub"), {"Retail": ["Beta"]})

    def test_eazyreach_reading(self):
        empty = services.read_contact(None, {"phones": []})
        self.assertEqual((empty["email"], empty["phone"], empty["status"]),
                         ("Not found", "Not found", "Not found"))
        found = services.read_contact(
            {"emails": ["a@b.co", "x@b.co"]},
            {"status": "success", "phones": [{"phone": "+911", "type": "work"},
                                             {"phone": "+912", "type": "mobile"}]})
        self.assertEqual(found, {"email": "a@b.co", "status": "Found", "phone": "+912, +911"})

    def test_eazyreach_errors(self):
        settings = {"EAZYREACH_CLIENT_ID": "id", "EAZYREACH_CLIENT_SECRET": "s"}
        services._token.update(value="", expires=0)
        calls = []

        def fake_post(path, body, token=None):
            calls.append(path)
            if path.endswith("createAuthToken/"):
                return {"authToken": "t"}
            if path.endswith("linkedin-emails"):
                raise services._HTTPError(404)
            raise services._HTTPError(402)

        with mock.patch.object(research, "setting", settings.get), \
                mock.patch.object(services, "_post", fake_post):
            link = "https://www.linkedin.com/in/x"
            self.assertIsNone(services._lookup("/b2b/linkedin-emails", link))  # 404: no profile
            with self.assertRaisesRegex(services.ContactError, "balance"):
                services._lookup("/b2b/linkedin-phones", link)
        self.assertEqual(calls.count("/b2b/createAuthToken/"), 1)  # token reused

    def test_sheet_save_appends_then_removes_old_rows(self):
        calls = []

        def fake_call(session, method, path, **kwargs):
            calls.append((method, path, kwargs.get("json")))
            return {}

        existing = [["Company name"], ["Acme"], ["Other"]]
        with mock.patch.object(sheets, "_session"), \
                mock.patch.object(sheets, "_tab_id", return_value=7), \
                mock.patch.object(sheets, "_values", return_value=existing), \
                mock.patch.object(sheets, "_call", fake_call):
            link = sheets.write_rows(["Company name"], "Acme", [["Acme"]])
        self.assertTrue(link.endswith("#gid=7"))
        self.assertTrue(calls[0][1].endswith(":append"))
        removed = calls[1][2]["requests"][0]["deleteDimension"]["range"]
        self.assertEqual((removed["startIndex"], removed["endIndex"]), (1, 2))

    def test_manual_people_parsing(self):
        text = ("Asha Rao, Co-founder, https://www.linkedin.com/in/asha-rao\n"
                "\n"
                "linkedin.com/in/vik-s | Vik Shah | CEO & Founder\n"
                "Ria Jain \u2013 Finance Manager \u2013 in.linkedin.com/in/ria-jain.")
        people = server.parse_people({"text": text})["people"]
        self.assertEqual([p["name"] for p in people], ["Asha Rao", "Vik Shah", "Ria Jain"])
        self.assertEqual(people[0]["designation"], "Co-founder")
        self.assertEqual(people[1]["designation"], "CEO & Founder")
        self.assertEqual(people[2]["linkedin"], "https://in.linkedin.com/in/ria-jain")
        for bad in ("", "Asha Rao, CEO", "https://www.linkedin.com/in/x",
                    "Asha, https://evil.com/in/asha"):
            with self.assertRaises(server.UserError):
                server.parse_people({"text": bad})

    def fill_inbox(self, *rows):
        inbox._read()  # creates the file with its header
        with inbox._file().open("a", newline="", encoding="utf-8") as handle:
            import csv
            csv.writer(handle).writerows(rows)

    def status(self, name):
        return next(r[inbox.STATUS] for r in inbox._read()[1:] if r[0] == name)

    def test_inbox_researches_oldest_pending_and_marks_it(self):
        self.fill_inbox(["Done Co", "done.com", "", "", "Saved 1 contact(s)"],
                        ["Acme", "acme.com", "Seed", "", ""],
                        ["Beta", "beta.com", "", "", ""],
                        ["", "", "", "", ""])
        self.assertEqual(server.inbox_status()["pending"], 2)
        company = server.inbox_next({})
        self.assertEqual(company["name"], "Acme")
        self.assertEqual(company["trigger"], "Funding, Seed")
        self.assertEqual(company["inbox_left"], 1)
        self.assertTrue(self.status("Acme").startswith("Researched"))
        self.assertEqual(server.inbox_status()["next"], "Beta")

        company = server.search_people({"id": company["id"]})
        server.get_contacts({"id": company["id"], "pocs": company["suggestions"]})
        server.save_to_sheet({"id": company["id"]})
        self.assertTrue(self.status("Acme").startswith("Saved 1 contact(s)"))
        self.assertEqual(self.status("Done Co"), "Saved 1 contact(s)")

    def test_inbox_skips_bad_rows_and_reports_empty(self):
        self.fill_inbox(["Broken", "not a site", "", "", ""])
        with self.assertRaises(server.UserError):
            server.inbox_next({})
        self.assertTrue(self.status("Broken").startswith("Skipped"))
        with self.assertRaises(server.UserError):
            server.inbox_next({})
        self.assertEqual(server.inbox_status()["pending"], 0)

    def test_inbox_mark_follows_the_name_when_rows_move(self):
        self.fill_inbox(["Acme", "acme.com", "", "", ""])
        company = server.inbox_next({})
        rows = inbox._read()
        rows.insert(1, ["New Co", "new.com", "", "", ""])  # someone added a row above
        inbox._write_local(rows)
        company = server.search_people({"id": company["id"]})
        server.get_contacts({"id": company["id"], "pocs": company["suggestions"]})
        server.save_to_sheet({"id": company["id"]})
        self.assertEqual(self.status("New Co"), "")
        self.assertTrue(self.status("Acme").startswith("Saved"))


class LoginTest(unittest.TestCase):
    """Runs the real server on a spare port with login switched on."""

    def setUp(self):
        import threading
        from http.server import ThreadingHTTPServer
        settings = {"APP_EMAIL": "Me@Example.com", "APP_PASSWORD": "right-pass"}
        patch = mock.patch.object(research, "setting", lambda name: settings.get(name, ""))
        patch.start()
        self.addCleanup(patch.stop)
        auth._fails.clear()
        nosleep = mock.patch.object(auth.time, "sleep")
        nosleep.start()
        self.addCleanup(nosleep.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def request(self, path, data=None, cookie="", content_type="application/x-www-form-urlencoded"):
        import http.client
        conn = http.client.HTTPConnection(*self.server.server_address)
        headers = {"Cookie": cookie, "Host": "lead-desk.onrender.com"}
        if data is not None:
            headers["Content-Type"] = content_type
        conn.request("POST" if data is not None else "GET", path,
                     body=data.encode() if data is not None else None, headers=headers)
        response = conn.getresponse()
        body = response.read()
        conn.close()
        return response, body

    def login(self, email, password):
        from urllib.parse import urlencode
        return self.request("/login", urlencode({"email": email, "password": password}))

    def test_pages_need_login(self):
        response, _ = self.request("/")
        self.assertEqual((response.status, response.getheader("Location")), (303, "/login"))
        response, _ = self.request("/api/sheet")
        self.assertEqual(response.status, 401)
        response, _ = self.request("/api/company", "{}", content_type="application/json")
        self.assertEqual(response.status, 401)
        self.assertEqual(self.request("/healthz")[0].status, 200)

    def test_only_the_right_account_gets_in(self):
        for email, password in (("me@example.com", "wrong"), ("other@example.com", "right-pass"),
                                ("", "")):
            response, _ = self.login(email, password)
            self.assertEqual(response.status, 401)
            self.assertIsNone(response.getheader("Set-Cookie"))
        response, _ = self.login(" ME@example.com ", "right-pass")
        self.assertEqual(response.status, 303)
        cookie = response.getheader("Set-Cookie")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        session = cookie.split(";")[0]
        self.assertEqual(self.request("/", cookie=session)[0].status, 200)
        tampered = session[:-1] + ("1" if session.endswith("0") else "0")
        self.assertEqual(self.request("/", cookie=tampered)[0].status, 303)

    def test_lockout_after_wrong_guesses(self):
        for _ in range(auth.MAX_FAILS):
            self.login("me@example.com", "nope")
        response, body = self.login("me@example.com", "right-pass")  # right, but locked
        self.assertEqual(response.status, 401)
        self.assertIn(b"Too many", body)

    def test_other_websites_cannot_post(self):
        import http.client
        conn = http.client.HTTPConnection(*self.server.server_address)
        conn.request("POST", "/login", body=b"email=me%40example.com&password=right-pass",
                     headers={"Content-Type": "application/x-www-form-urlencoded",
                              "Host": "lead-desk.onrender.com", "Origin": "https://evil.example"})
        self.assertEqual(conn.getresponse().status, 403)
        conn.close()

    def post_login(self, **headers):
        import http.client
        conn = http.client.HTTPConnection(*self.server.server_address)
        conn.request("POST", "/login", body=b"email=me%40example.com&password=right-pass",
                     headers={"Content-Type": "application/x-www-form-urlencoded",
                              "Host": "lead-desk.onrender.com", **headers})
        response = conn.getresponse()
        conn.close()
        return response

    def test_browser_sign_in_with_hidden_origin(self):
        # Browsers send "Origin: null" on form posts under strict referrer policies.
        self.assertEqual(self.post_login(**{"Origin": "null", "Sec-Fetch-Site": "same-origin"}).status, 303)
        self.assertEqual(self.post_login(**{"Origin": "null", "Sec-Fetch-Site": "cross-site"}).status, 403)
        self.assertEqual(self.post_login(Origin="null").status, 403)
        self.assertEqual(self.post_login(Origin="https://lead-desk.onrender.com").status, 303)
        self.assertEqual(self.request("/login")[0].getheader("Referrer-Policy"), "same-origin")


if __name__ == "__main__":
    unittest.main()
