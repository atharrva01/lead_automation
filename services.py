"""Contact lookup with Hunter.io (demo). DeBounce and EazyReach can replace it later."""

import json
import urllib.error
import urllib.parse
import urllib.request

import research

FINDER = "https://api.hunter.io/v2/email-finder?"


class ContactError(Exception):
    """The message is safe to show on screen."""


def _name_parts(name):
    # Drop credentials such as ", CFA" and anything in brackets.
    words = name.split(",")[0].split("(")[0].split()
    if len(words) < 2:
        return {"full_name": " ".join(words) or name}
    return {"first_name": words[0], "last_name": words[-1]}


def read_contact(data):
    email = data.get("email")
    phone = data.get("phone_number") or "Not available"
    if not email:
        return {"email": "Not found", "phone": phone, "status": "Not found"}
    score = data.get("score")
    if data.get("accept_all"):
        status = f"Unconfirmed: domain accepts any address (score {score})"
    elif (data.get("verification") or {}).get("status") == "valid":
        status = f"Verified (score {score})"
    else:
        status = f"Unconfirmed (score {score})"
    return {"email": email, "phone": phone, "status": status}


def find_contact(person, website):
    """Look up one person. A found email uses one Hunter credit."""
    key = research.setting("HUNTER_API_KEY")
    if not key:
        raise ContactError("No Hunter key in .env.")
    params = {"domain": research._domain(website), **_name_parts(person["name"])}
    # The key goes in a header so it never appears in a web address.
    request = urllib.request.Request(FINDER + urllib.parse.urlencode(params),
                                     headers={"X-API-KEY": key})
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            return read_contact(json.load(response)["data"])
    except urllib.error.HTTPError as error:
        if error.code == 451:  # the person asked Hunter not to process their data
            return read_contact({})
        reasons = {401: "Hunter did not accept the key.",
                   403: "Hunter's rate limit was reached. Wait a minute.",
                   429: "Your Hunter credits are used up."}
        raise ContactError(reasons.get(error.code, f"Hunter returned error {error.code} "
                                                   f"for {person['name']}."))
    except (OSError, ValueError, KeyError, AttributeError):
        raise ContactError("Hunter could not be reached.")
