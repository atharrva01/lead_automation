"""Who in sales should get a new company, from the team's assignment rules.

Rules (kept in private/sales_team.json, not in git, because it holds names and emails):
- All liability policies go to the liability sales manager.
- Every other policy goes to the regional team for the company's state.
- Several proposals mean several people: a company that needs a liability policy and a
  property policy gets both the liability manager and its regional owner.
- A state with no rule of its own (for example Haryana) takes the team of the nearest state
  that has one; the card says so. The "nearest" map lives in the same private file.
- A company already in the sales sheet keeps the Sales POC written there: nobody new is
  suggested."""

import json
from pathlib import Path

import insights
import research


def _rules():
    path = Path(__file__).parent / (research.setting("SALES_TEAM_FILE") or "private/sales_team.json")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# Used when the private file is missing or has no abm_team list, so the dropdown never
# comes up empty. Names only; the file can override it.
DEFAULT_ABM_TEAM = ["Ria", "Shravan", "Aagam", "Om", "Vienaa", "Chaitra", "Atharva"]


def abm_team():
    return (_rules() or {}).get("abm_team") or DEFAULT_ABM_TEAM


def people_names():
    """Every sales person named in the assignment file, for tidying names from the sheets."""
    rules = _rules() or {}
    groups = [*rules.get("teams", []), rules.get("liability") or {}]
    return [p["name"] for g in groups for p in g.get("people", [])]


def _team_for(rules, state):
    """(team, note). Falls back to the nearest state that has a rule."""
    team = next((t for t in rules["teams"] if state in t["states"]), None)
    if team:
        return team, ""
    near = (rules.get("nearest") or {}).get(state)
    team = next((t for t in rules["teams"] if near in t["states"]), None) if near else None
    if team:
        return team, f"No rule for {state}; nearest is {near}, so the {team['team']} team."
    return None, f"No sales rule for {state}. Ask who should take it."


def existing_names(company, field="sales_poc"):
    """Names already written in the sales sheet for this company, newest row first."""
    names = []
    for row in company.get("history") or []:
        name = (row.get(field) or "").strip()
        if name and name not in names:
            names.append(name)
    return names


def suggest(company):
    """{"state", "state_source", "assignments": [{"why", "team", "people"}], "notes": [...]}"""
    rules = _rules()
    state = company.get("state", "")
    out = {"state": state, "state_source": company.get("state_source", ""),
           "assignments": [], "notes": [], "existing": existing_names(company)}
    if out["existing"]:  # the sheet already says who has this company
        return out
    if not rules:
        out["notes"].append("The sales team file is missing, so no sales POC can be suggested.")
        return out
    names = [p.get("policy", "") for p in company.get("policies") or []]
    liability = [n for n in names if n in insights.POLICIES["Liability"]]
    other = [n for n in names if n not in liability]
    if liability:
        group = rules["liability"]
        out["assignments"].append({"why": ", ".join(liability),
                                   "team": group["team"], "people": group["people"]})
    if other or not names:  # no policies picked yet: the region still decides
        why = (", ".join(other) if other else "Regional owner") + (f" ({state})" if state else "")
        if state:
            team, note = _team_for(rules, state)
            if team:
                out["assignments"].append({"why": why, "team": team["team"], "people": team["people"]})
            if note:
                out["notes"].append(note)
        else:
            out["notes"].append("State not known. Choose it in Edit to see the regional owner.")
    return out
