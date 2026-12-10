# ADR 0027: appetite wording table

Status: **accepted as a working default, 2026-12-04** (owner: "use your proposed table"). The owner
confirmed the table as proposed, not the carriers: every row is still an interpretation and stays in
`docs/verify.md`. A label not in the table maps to `unknown`, a coverage gap and never a guess. Code:
`core/enrichment/wording.py` (the table), `appetite_rows.py` (the mapper), `core/db/repositories/appetite.py`
(writes with the chunk, same transaction; rows follow the chunk's state; reads join live chunks).
A star footnote is the page's own `*...` line, else the table's notes.

## Why this exists

`appetite_rows.appetite` has five values (`target`, `acceptable`, `restricted`, `declined`,
`unknown`). `docs/07-resolution.md` orders them (`target < acceptable < restricted < declined`) but
no document defines them, and each carrier uses its own words. None of the five guides explains its
labels beyond the label itself (checked 2026-12-04 in every legend and every prose chunk of pages
1 to 9). So the mapping is **an interpretation of the carrier's words**, and a wrong one becomes an
answer. The carrier's own label is always kept in the row's `provenance` (`raw_label`), so a mapping
can be corrected later without re-reading the document.

## The five levels, as proposed (the owner confirms these first)

| Level | Meaning used here |
|---|---|
| `target` | the carrier says it actively wants this class or line |
| `acceptable` | the carrier writes it in the ordinary course, with no stated preference |
| `restricted` | the carrier writes it only selectively, case by case, or under stated limits |
| `declined` | the carrier says it does not write it |
| `unknown` | the label does not say, or says two things, or says "ask us": reported as a gap |

## Per carrier

Counts are the number of cells read from the real guide (golden fixtures, 2026-12-03).

| Carrier | Carrier's own label | Cells | Proposed level | Basis | Doubt |
|---|---|---|---|---|---|
| AmTrust (MKT6404) | Preferred | 348 | `target` | "Preferred" is the top legend entry | low |
| AmTrust | Eligible | 142 | `acceptable` | written, not marked preferred | medium: could be `restricted` |
| AmTrust | Ineligible or Not Available at this time | 14 | `declined` | the carrier's words say not written; "at this time" means it may change | low |
| Chubb (2024) | Strong Appetite | 457 | `target` | | low |
| Chubb | Qualified - Each Risk Considered On its Merits | 41 | `restricted` | case by case | medium |
| Chubb | Limited or No Appetite (printed "Limited or No App") | 88 | `restricted` | one label covers two levels ("limited" and "no"): the lower reading would be `declined`, so a producer reading `restricted` may over-place | **high: owner decides** |
| Chubb | Contact your underwriter | 8 | `unknown` | the carrier defers | low |
| CNA (2026) | Actively written - within appetite | 243 | `target` | | medium: could be `acceptable` |
| CNA | Potential P&C program capability - subject to underwriting criteria | 6 | `restricted` | conditional | medium |
| CNA | Selectively or not written | 22 | `restricted` | one label covers two levels, as Chubb's | **high: owner decides** |
| CNA | both marks on one cell (Potential capability and Actively written) | 1 | `unknown` | the guide shows two meanings and resolves neither; a pick would be a guess (invariant 17) | low |
| biBERK (2021) | Yes | 932 | `acceptable` | writes it; no preference is stated | medium |
| biBERK | No | 297 | `declined` | | low |
| biBERK | Maybe | 42 | `restricted` | case by case, often with a state list in the note | medium |
| biBERK | Not Applicable to Industry | 332 | `not_applicable` (was `unknown`; ADR 0028, migration 0023) | the line does not apply to the class: the carrier said so, it is neither a gap nor a refusal | low |
| Travelers (select accounts) | JUST RIGHT | 1062 | `target` | the carrier's own best category | medium |
| Travelers | DEFINITELY MAYBE | 344 | `restricted` | case by case | medium |
| Travelers | IT'S NOT YOU; IT'S US | 324 | `declined` | | low |
| Travelers | "Wholesalers and Distributors Northfield Excess & Surplus" (a swatch on pages 56 and 57) | 158 | `unknown` | written through a different company (Northfield E&S), not Travelers' admitted paper: it needs its own program, which does not exist yet | **high: owner decides** |

The Hartford state guides give no grid: they list classes the carrier writes. They produce no
`appetite_rows` until the owner decides what that wording means (`docs/verify.md`).

## Lines of business: column label to `lob_code`

`lines_of_business` is empty (migration 0003: "taxonomy not specified yet"). Proposed codes, one
per label printed in a guide:

| Code | Labels that map to it (carrier) |
|---|---|
| `BOP` | BOP (AmTrust, biBERK, CNA); BOP/PKG (Travelers); Chubb BOP & GL |
| `PKG` | PKG (AmTrust); BOP/PKG (Travelers) |
| `GL` | General Liability (biBERK); Chubb BOP & GL |
| `WC` | WC (AmTrust, Travelers); Workers' Comp (biBERK, Chubb, CNA) |
| `UMB` | UMB (AmTrust, Travelers); Umbrella (Chubb); UMBRELLA (CNA) |
| `AUTO` | Auto (AmTrust, Chubb); COMM AUTO (Travelers); AUTO+ (CNA) |
| `IM` | IM (AmTrust) |
| `CYBER` | Cyber (AmTrust, Chubb) |
| `EPLI` | EPLI (AmTrust); Employment Practices (Chubb) |
| `EO` | Professional Liability- E/O (biBERK); the "+" in Chubb's "Cyber; E&O indicated with +" |
| `FIDUCIARY` | Fiduciary Liability (Chubb) |
| `DO` | Directors & Officers (Chubb) |
| `CRIME` | Crime (Chubb) |

Open questions for the owner:
1. A combined column ("Chubb BOP & GL", "BOP/PKG*") would write **one row per line, with the same
   appetite**, and say so in `provenance`. The alternative is a combined code. Which?
2. CNA's "AUTO+": the guide does not say what the "+" adds. Mapped to `AUTO`, flagged.
3. Chubb's "+" on the Cyber column marks E&O. A "+" row becomes an `EO` row; a row without it
   produces no `EO` row (absence of a "+" is not a decline).
4. A footnote star ("BOP/PKG*", "Engineers or Architects*") is not a level; it goes to
   `provenance.footnote` and lowers `confidence`, never changes the level.

## What is still not decided

- Whether `target` should ever be assigned from one carrier's superlative ("Actively written").
- The class system: the guides name classes in words only, so `class_label` carries the name and
  `class_code` stays NULL until a code crosswalk exists (`docs/verify.md`).

## Addendum 2026-12-10: the table as data, one table (not yet switched)

`seeds/level_words.csv` (`carrier, word, level, confidence, evidence`; `carrier` blank = a general
word) now holds every row of `core/enrichment/wording.py` `LEVELS`, copied by script, `evidence = ADR
0027`. `core/enrichment/level_words.py` resolves a level by the document's legend, the carrier's row,
the general row, then `unknown` with review reason `unmapped_legend_token`; never a guess. One table,
one lookup path (owner ruling 2026-12-10: not two). `wording.py` is UNCHANGED and still what enrichment
reads: switching it is its own change, after the e3 re-enrich (ADR 0046) is done, with its own version
bump and re-enrich, and `test_every_row_of_the_old_wording_table_is_in_the_seed_unchanged` is what
makes that switch safe. No row was added beyond the old table.
