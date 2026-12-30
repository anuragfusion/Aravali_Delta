"""The shared vocabulary: the only fixed meanings in the dynamic reader. State and province codes (as dev
stores them, e.g. US-TX), the pilot's line codes, and the appetite scale. Names are here only so code can
check that a quote really names the state the model coded; they never decide anything on their own."""

import re

US = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts",
    "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico",
    "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "PR": "Puerto Rico", "VI": "Virgin Islands",
    "GU": "Guam",
}
CA_PROV = {
    "AB": "Alberta", "BC": "British Columbia", "MB": "Manitoba", "NB": "New Brunswick", "NL": "Newfoundland",
    "NS": "Nova Scotia", "NT": "Northwest Territories", "NU": "Nunavut", "ON": "Ontario",
    "PE": "Prince Edward Island", "QC": "Quebec", "SK": "Saskatchewan", "YT": "Yukon",
}
STATES = {f"US-{k}": v for k, v in US.items()} | {f"CA-{k}": v for k, v in CA_PROV.items()}
ALL_US = "US-ALL"  # the document says it applies in every US state; a model decides that, never a word list
SOME_US = "US-SOME"  # limited in some US states the document does not name: a limited note only, never a filter;
                     # set only from the territory check's "unnamed" answer (DYNAMIC_RULES.md, version 6)

LINES = ["BOP", "GL", "PROPERTY", "WC", "AUTO", "UMBRELLA", "EXCESS", "CYBER", "DO", "EPLI", "EO", "PROFESSIONAL",
         "INLAND_MARINE", "CRIME", "FIDUCIARY", "BUILDERS_RISK", "POLLUTION", "MARINE", "MANAGEMENT_LIABILITY", "OTHER"]

SCALE = ["writes", "refers", "does_not_write", "not_stated", "not_appetite"]


def state_named(code: str, quote: str) -> bool:
    """Does the quote name this state? Full name, or the two-letter code as a separate token. US-ALL has no name to
    look for, so it needs only a quote (callers check that the quote is on the page); whether the words mean every
    state is the territory check's call, not a phrase list's (DYNAMIC_RULES.md, version 4)."""
    if code == ALL_US:
        return bool((quote or "").strip())
    name = STATES.get(code)
    if not name or not quote:
        return False
    short = code.split("-")[1]
    q = quote.replace("\u00a0", " ")
    return bool(re.search(rf"\b{re.escape(name)}\b", q, re.I) or re.search(rf"(?<![A-Za-z]){short}(?![A-Za-z])", q))


def valid_state(code: str) -> bool:
    return code in STATES or code == ALL_US


def valid_line(code: str) -> bool:
    return code in LINES
