"""Which Indian state a company is based in, found without any paid call.

1. Cities and states named in the website text (the footer address is usually there).
2. Otherwise the two letters in the CIN (the state of the registered office).
The answer says where it came from, and a person can always correct it on the card."""

import re

STATES = ["Andhra Pradesh", "Assam", "Bihar", "Chhattisgarh", "Delhi", "Goa", "Gujarat",
          "Haryana", "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand", "Karnataka", "Kerala",
          "Madhya Pradesh", "Maharashtra", "Odisha", "Punjab", "Rajasthan", "Tamil Nadu",
          "Telangana", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Chandigarh", "Puducherry",
          "Meghalaya", "Tripura", "Manipur", "Nagaland", "Mizoram", "Arunachal Pradesh", "Sikkim",
          "Ladakh"]

# Spellings and well-known cities that point to a state.
PLACES = {
    "Maharashtra": ["maharashtra", "mumbai", "pune", "thane", "navi mumbai", "nagpur", "nashik",
                    "aurangabad"],
    "Gujarat": ["gujarat", "ahmedabad", "surat", "vadodara", "rajkot", "gandhinagar"],
    "Rajasthan": ["rajasthan", "jaipur", "jodhpur", "udaipur", "kota"],
    "Karnataka": ["karnataka", "bengaluru", "bangalore", "mysuru", "mysore", "mangaluru", "hubli"],
    "Kerala": ["kerala", "kochi", "cochin", "thiruvananthapuram", "trivandrum", "kozhikode"],
    "Andhra Pradesh": ["andhra pradesh", "visakhapatnam", "vizag", "vijayawada", "amaravati"],
    "Telangana": ["telangana", "hyderabad", "secunderabad"],
    "Tamil Nadu": ["tamil nadu", "tamilnadu", "chennai", "coimbatore", "madurai"],
    "Delhi": ["new delhi", "delhi"],
    "Haryana": ["haryana", "gurgaon", "gurugram", "faridabad"],
    "Uttar Pradesh": ["uttar pradesh", "noida", "greater noida", "lucknow", "ghaziabad", "kanpur"],
    "Punjab": ["punjab", "ludhiana", "amritsar", "mohali"],
    "Himachal Pradesh": ["himachal pradesh", "shimla"],
    "Assam": ["assam", "guwahati"],
    "Bihar": ["bihar", "patna"],
    "Madhya Pradesh": ["madhya pradesh", "indore", "bhopal"],
    "West Bengal": ["west bengal", "kolkata", "calcutta"],
    "Odisha": ["odisha", "bhubaneswar"],
    "Goa": ["goa", "panaji"],
    "Uttarakhand": ["uttarakhand", "dehradun"],
    "Jharkhand": ["jharkhand", "ranchi"],
    "Chhattisgarh": ["chhattisgarh", "raipur"],
    "Chandigarh": ["chandigarh"],
}
# The two letters inside a CIN.
CIN_CODES = {"MH": "Maharashtra", "GJ": "Gujarat", "RJ": "Rajasthan", "KA": "Karnataka",
             "KL": "Kerala", "AP": "Andhra Pradesh", "TG": "Telangana", "TN": "Tamil Nadu",
             "DL": "Delhi", "HR": "Haryana", "UP": "Uttar Pradesh", "PB": "Punjab",
             "HP": "Himachal Pradesh", "AS": "Assam", "BR": "Bihar", "MP": "Madhya Pradesh",
             "WB": "West Bengal", "OR": "Odisha", "GA": "Goa", "UT": "Uttarakhand",
             "JH": "Jharkhand", "CT": "Chhattisgarh", "CH": "Chandigarh", "JK": "Jammu and Kashmir",
             # Some CINs carry the Registrar's office instead of the state: PN is Pune.
             "PN": "Maharashtra", "PY": "Puducherry", "ML": "Meghalaya", "TR": "Tripura",
             "MN": "Manipur", "NL": "Nagaland", "MZ": "Mizoram", "AR": "Arunachal Pradesh",
             "SK": "Sikkim"}
CIN_CITIES = {"PN": "Pune"}

_PATTERNS = [(state, re.compile(r"\b(?:%s)\b" % "|".join(re.escape(p) for p in sorted(words, key=len, reverse=True))))
             for state, words in PLACES.items()]


# Cities only (not state names), to say "Pune, Maharashtra" instead of just the state.
CITIES = {city: state for state, words in PLACES.items() for city in words
          if city not in {state.lower(), state.lower().replace(" ", "")}}
_CITY = re.compile(r"\b(%s)\b" % "|".join(re.escape(c) for c in sorted(CITIES, key=len, reverse=True)))


def city_from_text(text, state=""):
    """The most-mentioned city of that state (any state if none given), title-cased."""
    found = [c for c in _CITY.findall(str(text or "").lower()) if not state or CITIES[c] == state]
    if not found:
        return ""
    best = max(set(found), key=found.count)
    return {"bangalore": "Bengaluru", "gurgaon": "Gurugram", "cochin": "Kochi"}.get(best, best.title())


def from_text(text):
    """The state named most often, but only if it clearly beats the others. Else ''."""
    text = str(text or "").lower()
    counts = sorted(((len(p.findall(text)), s) for s, p in _PATTERNS), reverse=True)
    if not counts or counts[0][0] == 0:
        return ""
    if len(counts) > 1 and counts[1][0] == counts[0][0]:
        return ""  # a tie: the site lists several places, so it is not clear where they are
    return counts[0][1]


def from_cin(cin):
    cin = str(cin or "").upper()
    return CIN_CODES.get(cin[6:8], "") if len(cin) == 21 else ""


def find(text_state, cin, city=""):
    """(state, city, where it came from)."""
    if text_state:
        return text_state, city, "website"
    state = from_cin(cin)
    if state:
        return state, CIN_CITIES.get(str(cin).upper()[6:8], ""), "CIN (registered office)"
    return "", "", ""
