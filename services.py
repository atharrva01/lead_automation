"""Contact lookup with the EazyReach API: work emails and phone numbers from a LinkedIn
profile link. Docs: https://docs.eazyreach.app/eazyreach/llms.txt"""

import json
import threading
import time
import urllib.error
import urllib.request

import research

BASE = "https://api.superflow.run"
TOKEN_LIFE = 50 * 60  # tokens last an hour; renew a little early

_token = {"value": "", "expires": 0.0}
_token_lock = threading.Lock()


class ContactError(Exception):
    """The message is safe to show on screen."""


class _HTTPError(Exception):
    def __init__(self, code):
        self.code = code


def _post(path, body, token=None):
    # Without a browser-like User-Agent, Cloudflare in front of the API refuses the call.
    headers = {"Content-Type": "application/json", "Accept": "application/json",
               "User-Agent": "LeadDesk/1.0"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                     headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise _HTTPError(error.code)
    except (OSError, ValueError):
        raise ContactError("EazyReach could not be reached.")


def _auth_token(renew=False):
    with _token_lock:
        if renew or time.time() >= _token["expires"]:
            client_id = research.setting("EAZYREACH_CLIENT_ID")
            secret = research.setting("EAZYREACH_CLIENT_SECRET")
            if not client_id or not secret:
                raise ContactError("No EazyReach client ID and secret in .env.")
            try:
                data = _post("/b2b/createAuthToken/",
                             {"clientId": client_id, "clientSecret": secret})
            except _HTTPError:
                raise ContactError("EazyReach did not accept the client ID and secret.")
            if not isinstance(data, dict) or not data.get("authToken"):
                raise ContactError("EazyReach did not return a login token.")
            _token.update(value=data["authToken"], expires=time.time() + TOKEN_LIFE)
        return _token["value"]


def _lookup(path, linkedin):
    """Returns the response, or None if EazyReach has no profile for the link."""
    body = {"linkedinUrl": linkedin}
    for attempt in (1, 2):
        try:
            return _post(path, body, _auth_token(renew=attempt == 2))
        except _HTTPError as error:
            if error.code == 401 and attempt == 1:
                continue  # token expired early; get a new one and try once more
            if error.code == 404:
                return None
            reasons = {400: "EazyReach did not accept this LinkedIn link.",
                       401: "EazyReach refused the login token.",
                       402: "Your EazyReach balance is too low. Add credits and try again.",
                       403: "This EazyReach plan does not allow API lookups.",
                       429: "EazyReach rate limit reached. Wait a minute."}
            raise ContactError(reasons.get(error.code, f"EazyReach returned error {error.code}."))


def read_contact(email_data, phone_data):
    emails = [e for e in (email_data or {}).get("emails") or [] if isinstance(e, str) and "@" in e]
    phones = [p for p in (phone_data or {}).get("phones") or [] if isinstance(p, dict) and p.get("phone")]
    # Mobiles first: they are the direct lines.
    phones.sort(key=lambda p: p.get("type") != "mobile")
    return {"email": emails[0] if emails else "Not found",
            "status": "Found" if emails else "Not found",
            "phone": ", ".join(p["phone"] for p in phones[:2]) or "Not found"}


def find_contact(person, website=None):
    """Look up one person's work email and phone. EazyReach charges only when it finds
    something, and repeat lookups of the same person are free."""
    link = person["linkedin"]
    emails = _lookup("/b2b/linkedin-emails", link)
    phones = _lookup("/b2b/linkedin-phones", link)
    return read_contact(emails, phones)
