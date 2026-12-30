# ADR 0079: a headed segment column is read, and its group runs onto the next page (2026-12-14)

> Merge note (2026-12-29): this record was ADR 0059 on the shubham line and is ADR 0079 on the merged line (docs/decisions/RENUMBERED.md). Its code was left out of the merged line, superseded by the insight-ingestion plan; the record is kept as history.


Status: **built on branch `shubham`, 2026-12-14**, after the owner's "yes do it" on the plan. Amends
ADR 0036 (which read only the ruled layout). Tests first. Chunker c14 -> c15.

## Problem

A question about auto repair could not find AmTrust's "Repair Shop - Minor" or "Repair Shop - Major":
nothing stored said they were automotive. AmTrust's Small Business Appetite Guide (BOP, MKT6424) prints
two label columns, "Segment | AmTrust Class Type". Page 1's segment is "Auto Service Repair", printed
once at the top of all eight rows. The rule reader read only the class column: all 302 AmTrust rows,
on 21 pages, lost their segment ("Auto Service Repair", "Contractors", "Office", "Restaurants", ...).

ADR 0036's segment rule was built on Chubb's layout and did not apply: Chubb's names are bold and
centred on their group, with a short rule between groups, and a page has two or more groups. AmTrust's
names are printed at the TOP of the group, there are no rules in the column, the parse does not mark
them bold, and most pages hold a single segment. A group also runs on: page 5's Segment column is
empty and its rows are page 4's "Office" (the page banner says Office too).

## Decision

1. `core/chunking/segments.py` `headed_column`: a column left of the row labels is a segment column when
   it has its own header cell on the column headers' line (AmTrust's "Segment", beside "AmTrust Class
   Type", "BOP", "WC"). The rule keys on that header cell existing, never on its words or a carrier.
   Below it, the unclaimed words left of the labels are names, bold or not; a line closer to the one
   above than 1.6 word heights is the same name, wrapped. Each name covers its rows from the row it
   starts on down to the row before the next name. One name may cover the whole page: the header says
   the column is there. Fail-safe, nothing read: no header cell; a first name that does not start at the
   table's first row; or names that do not GROUP rows (fewer than `segment_rows_per_name` = 2 rows per
   name on average: names on most rows are a second label column, such as a description beside a code).
   The two thresholds are layout parameters pinned to c15 (`core/parsing/params.py`, ADR 0071).
2. `core/chunking/matrix.py`: the ruled layout (ADR 0036) is tried first; the headed layout only when it
   found nothing. A table with group headings of its own is still left alone.
3. `core/chunking/document.py` `carry_segments`: on the next page, columns aligned (the same check as
   `carry_headers`), a table whose headed column holds no name continues the previous page's last
   group. Recorded as an `info` finding `segment_carried`. Only for the headed layout
   (`Matrix.segment_header`): a ruled column names every group it draws.
4. Unchanged from ADR 0036: the segment reaches each statement's text (`caption - segment - label -
   column`); the class label stays as printed except a leading `except`/`excluding` (option B); a
   chunk's `stable_path`, `slot_key` and `chunk_kind` do not change.

## Evidence

AmTrust Small Business Appetite Guide - Business Owner's Policy (BOP), MKT6424 05/25, pages 1, 2, 3, 5
and 18, rendered and compared by eye on 2026-12-14: page 1 "Auto Service Repair" (8 rows), page 2
"Contractors" (17), page 3 "Habitation - Apartments" (3), "Habitation - Condominium" (1), "Habitation -
Townhouse" (2), pages 5 and 18 empty columns under banners "Office" and "Service". Code:
`segments.headed_column`, `document.carry_segments`. Tests: `tests/unit/test_segments.py` (15 new, incl.
the fail-safes), `tests/golden/test_amtrust_segments.py` (4).

## Result

The BOP guide: every one of 302 rows has a segment (12 pages by carrying). Every other golden guide is
unchanged (Chubb 2024 and 2026, AmTrust MKT6404, CNA, EMC, Hartford, Arch; BiBerk and Travelers samples
not fetched on this machine).

Corpus dry run (`ops.dry_rebaseline`, all 110 live sources, no model): only the BOP guide changes, 302
rows replaced, appetite rows 1,806 -> 1,806, no halt; with the worker's setting
`STRUCTURE_READING_ENABLED=true` its 344 model-reading chunks are kept from cache (absent 0). The first
version of the rule also changed Chubb's `appetiteguide.pdf` (777 chunks): its "Industry | Description"
columns sit left of the SIC-code labels under their own header cells and were read as a segment with a
name on nearly every row. The grouping test above was added for that; Chubb is now unchanged.

Applied to dev 2026-12-14: run `01a27448-13fc-7260-a278-2383f4536bcb` ok, 302 inserted, 302 retired, 0
leftovers; live appetite rows on live chunks 1,806 (unchanged); every new chunk embedded. Retrieval,
before (a restored pre-c15 copy of dev) and after, `ops.retrieval_eval`: with the carrier filter (the
test sets' modes carrier, state, state+unstated) every split is identical. With no filter at all
(`open`): dev R@1 40.8 -> 43.5, R@5 69.0 -> 69.6; validation R@1 40.4 -> 43.9, R@5 78.9 unchanged;
drafted dev R@5 45.7 -> 45.0 and holdout R@5 74.0 -> 73.5 (one question each); sealed unchanged. The
drafted loss is a no-carrier question whose expected answer is a boilerplate line ("Certain coverages
vary by state") in one of many Hartford guides; AmTrust's Restaurants rows now rank for "restaurant".
The class step of the console (aravali-console) now picks "Repair Shop - Minor" and "Repair Shop -
Major" for auto repair, from the segment in the row text.

Found on the way, not decided here: that Chubb guide's stored row text holds only the SIC code ("... -
3721 - Chubb BOP: Ineligible"), never the class description beside it (845 rows; some pages are covered
by the model reading). It needs its own decision: which column is the class. Decided in ADR 0081.

## Not decided

Whether a page banner ("Office" top right) should name a group on its own. It is not used: the carried
group already agrees with every banner checked, and a banner alone is a weaker signal than the column.
