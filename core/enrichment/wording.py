"""Reference data, owner-confirmed 2026-12-04 (ADR 0027): what each carrier's own words mean.

Nothing is inferred here and nothing is read from a document. A label that is not in this table maps
to `unknown`, with the carrier's own words kept on the row. Confidence is how sure the mapping is, not
how sure the carrier is: 0.9 for a plain reading, 0.7 where the word could be read a level away, 0.5
where one label covers two levels ("Limited or No Appetite") and the reading may over- or under-place.
"""

import re

# VERIFY: every row below is the builder's reading of the carrier's label, confirmed by the owner as
# a working default, not by the carrier (docs/verify.md, ADR 0027)
LEVELS: dict[str, dict[str, tuple[str, float]]] = {
    "amtrust": {
        "preferred": ("target", 0.9),
        "eligible": ("acceptable", 0.7),
        "ineligible or not available at this time": ("declined", 0.9),
    },
    "chubb": {
        "strong appetite": ("target", 0.9),
        "qualified - each risk considered on its merits": ("restricted", 0.7),
        "limited or no app": ("restricted", 0.5),
        "contact your underwriter": ("unknown", 0.9),
        # Small Business Appetite Guide, Dec 2023 (owner ruling 2026-12-14, ADR 0061): read as AmTrust's
        "preferred": ("target", 0.9),
        "eligible": ("acceptable", 0.7),
        "limited eligibility": ("restricted", 0.7),
        "ineligible": ("declined", 0.9),
    },
    "cna": {
        "actively written - within appetite": ("target", 0.7),
        "potential p&c program capability - subject to underwriting criteria": ("restricted", 0.7),
        "selectively or not written": ("restricted", 0.5),
    },
    "biberk": {
        "yes": ("acceptable", 0.7),
        "no": ("declined", 0.9),
        "maybe": ("restricted", 0.7),
        "not applicable to industry": ("not_applicable", 0.9),
    },
    "travelers": {
        "just right": ("target", 0.7),
        "definitely maybe": ("restricted", 0.7),
        "it's not you; it's us": ("declined", 0.9),
        # another company's paper (Northfield E&S), not Travelers' own: it needs its own program
        "wholesalers and distributors northfield excess & surplus": ("unknown", 0.5),
    },
    # A class list, not a legend (ADR 0041): the list page's one sentence speaks for every class on it.
    # One list, no gradation, so `acceptable`, not `target` (owner ruling 2026-12-08, from the pages).
    "the hartford": {
        "offer our total account solution to all of these business classes.": ("acceptable", 0.9),
    },
    # The eligible class guide's legend and its "N/A" key (owner rulings 2026-12-16, ADR 0065)
    "penn national insurance": {
        "target classes with minimal or no underwriting referral needed": ("target", 0.9),
        "additional underwriting information required to determine eligibility": (
            "restricted",
            0.9,
        ),
        "not a desirable class": ("declined", 0.9),
        "not available for line of business indicated": ("declined", 0.9),
    },
}
UNKNOWN_CONFIDENCE = 0.9  # an `unknown` level is a statement that nothing is established
BOTH_MARKS = "both marks are shown"  # a cell marked twice: the guide resolves neither

# column label (lower case, no star, no bracketed note) to line-of-business codes
LOBS: dict[str, tuple[str, ...]] = {
    "bop": ("BOP",),
    "pkg": ("PKG",),
    "bop/ pkg": ("BOP", "PKG"),
    "bop/pkg": ("BOP", "PKG"),
    "chubb bop & gl": ("BOP", "GL"),
    # Chubb's Dec 2023 Small Business guide (owner rulings 2026-12-14, ADR 0061). Its product columns
    # CyberERM, DigiTech, ProERM and "Business Owner Accident (BOA)" are deliberately NOT mapped.
    "chubb bop": ("BOP",),
    "fiduciary": ("FIDUCIARY",),
    "epl": ("EPLI",),
    "d&o": ("DO",),
    "general liability": ("GL",),
    "gl": ("GL",),  # Penn National's grid column (owner ruling 2026-12-16, ADR 0065)
    "wc": ("WC",),
    "workers' comp": ("WC",),
    "umb": ("UMB",),
    "umbrella": ("UMB",),
    "auto": ("AUTO",),
    "auto+": ("AUTO",),  # the guide does not say what the "+" adds (ADR 0027)
    "comm auto": ("AUTO",),
    "im": ("IM",),
    "cyber": ("CYBER",),
    'cyber; e&o indicated with "+"': ("CYBER",),
    "epli": ("EPLI",),
    "employment practices": ("EPLI",),
    "professional liability- e/o": ("EO",),
    "fiduciary liability": ("FIDUCIARY",),
    "directors & officers": ("DO",),
    "crime": ("CRIME",),
    # The Hartford's page 1, under "We offer all the following lines for all business classes listed on
    # the next page" (owner ruling 2026-12-08). "(BOP)" is dropped by column_key.
    "business owner's policy": ("BOP",),
    "workers' compensation": ("WC",),
    "business auto": ("AUTO",),
}
E_AND_O_MODIFIER = "Indicates E&O"  # the "+" on Chubb's Cyber column: that class also has E&O

LOB_NAMES: dict[str, str] = {
    "BOP": "Business owners policy",
    "PKG": "Package policy",
    "GL": "General liability",
    "WC": "Workers' compensation",
    "UMB": "Umbrella / excess",
    "AUTO": "Commercial auto",
    "IM": "Inland marine",
    "CYBER": "Cyber liability",
    "EPLI": "Employment practices liability",
    "EO": "Professional liability (E&O)",
    "FIDUCIARY": "Fiduciary liability",
    "DO": "Directors and officers",
    "CRIME": "Crime",
}


def norm(label: str) -> str:
    """Lower case, one space between words, no trailing star: how labels are looked up."""
    return " ".join(label.replace("*", " ").lower().split())


def column_key(label: str) -> str:
    """Also drops a bracketed note, so "BOP (Available in 29 states)" finds "bop"."""
    return norm(re.sub(r"\([^)]*\)", " ", label))
