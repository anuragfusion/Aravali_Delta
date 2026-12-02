"""Jurisdictions: 56 US rows (50 states, DC, 5 territories) and 13 Canadian (10 provinces, 3 territories).

Codes are ISO 3166-2 subdivision codes. Names and kinds are plain geography.

Deliberately NOT seeded (they ship NULL, see docs/verify.md):
  - regulator_name  # VERIFY: needs the current regulator for each jurisdiction
  - jurisdiction_line_rules.private_market and every filing regime
    # VERIFY: monopolistic-state list, per line, from a current regulator source
  - Class code systems per state (NCCI/ISO content may be licensed)
"""

US_STATES = {
    "AL": "Alabama",
    "AK": "Alaska",
    "AZ": "Arizona",
    "AR": "Arkansas",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DE": "Delaware",
    "FL": "Florida",
    "GA": "Georgia",
    "HI": "Hawaii",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "IA": "Iowa",
    "KS": "Kansas",
    "KY": "Kentucky",
    "LA": "Louisiana",
    "ME": "Maine",
    "MD": "Maryland",
    "MA": "Massachusetts",
    "MI": "Michigan",
    "MN": "Minnesota",
    "MS": "Mississippi",
    "MO": "Missouri",
    "MT": "Montana",
    "NE": "Nebraska",
    "NV": "Nevada",
    "NH": "New Hampshire",
    "NJ": "New Jersey",
    "NM": "New Mexico",
    "NY": "New York",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PA": "Pennsylvania",
    "RI": "Rhode Island",
    "SC": "South Carolina",
    "SD": "South Dakota",
    "TN": "Tennessee",
    "TX": "Texas",
    "UT": "Utah",
    "VT": "Vermont",
    "VA": "Virginia",
    "WA": "Washington",
    "WV": "West Virginia",
    "WI": "Wisconsin",
    "WY": "Wyoming",
}
US_DISTRICT = {"DC": "District of Columbia"}
# VERIFY: territories carry their own insurance codes (docs/verify.md); loaded, never expanded into.
US_TERRITORIES = {
    "PR": "Puerto Rico",
    "GU": "Guam",
    "VI": "U.S. Virgin Islands",
    "AS": "American Samoa",
    "MP": "Northern Mariana Islands",
}
CA_PROVINCES = {
    "AB": "Alberta",
    "BC": "British Columbia",
    "MB": "Manitoba",
    "NB": "New Brunswick",
    "NL": "Newfoundland and Labrador",
    "NS": "Nova Scotia",
    "ON": "Ontario",
    "PE": "Prince Edward Island",
    "QC": "Quebec",
    "SK": "Saskatchewan",
}
CA_TERRITORIES = {"NT": "Northwest Territories", "NU": "Nunavut", "YT": "Yukon"}


def jurisdiction_rows() -> list[dict[str, str]]:
    groups = [
        ("US", "state", US_STATES),
        ("US", "district", US_DISTRICT),
        ("US", "territory", US_TERRITORIES),
        ("CA", "province", CA_PROVINCES),
        ("CA", "territory", CA_TERRITORIES),
    ]
    return [
        {"code": f"{country}-{abbr}", "country": country, "name": name, "kind": kind}
        for country, kind, names in groups
        for abbr, name in names.items()
    ]
