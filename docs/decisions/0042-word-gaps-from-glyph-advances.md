# ADR 0042: word gaps from glyph advances

Status: **accepted by the owner, 2026-12-08.** Amends ADR 0015 (LiteParse as the PDF parser). Corrects
ruling 5 of ADR 0041.

## The failure

Some PDFs set words apart by a positioning offset and print no space glyph. The Hartford's TX guide
sets "Electrical Equipment Distributors" with its letters at -0.024 em and its words at +0.103 em.
LiteParse (2.21.5, and 2.23.0, tried) reads no space there and returns `ElectricalEquipmentDistributors`.

The label then matches no query. In TX the class is printed a second time, correctly, so it was found
by luck. In AL/MS, "Custom Computer Programming" exists only in the joined form, so that class was
missing from two states and nothing said so. Nine guides had "Sound&Communication Equipment,
Installation&Repair". Title state lists read as "CT,ME,".

## The decision

**Read the gap from the geometry, never from the text.** LiteParse wraps PDFium. `pypdfium2` (the same
engine, BSD-3/Apache-2.0, pinned) exposes each glyph's advance box: from the pen position to the pen
position plus the glyph's advance. The space between two such boxes is exactly the offset the PDF
placed there, with the glyph's own shape taken out.

`core/chunking/spacing.respace` inserts a space where two consecutive glyphs of one LiteParse item are
more than **0.09 em** apart (em = the glyph's height) and no space is printed. It only acts when the
item's non-space characters are exactly its glyphs, in order. Anything else leaves the text as the
parser gave it: a mismatch is never guessed at. Rotated text is left alone. PDFium is not thread-safe
and ingest parses in threads, so its use is serialised behind one lock.

The parser version becomes `liteparse/2.21.5+s1+c2`, so every PDF source moves by a re-baseline run
(ADR 0040), not by approvals.

## The measurement (2026-12-08)

Every pair of consecutive glyphs on one line, across 11 carrier PDFs and the 21 Hartford guides,
measured as `(next.left - prev.right) / glyph height` on advance boxes. A pair is "inside a word" when
no space glyph sits between them, and "between words" when one does.

| | pairs | gap |
|---|---|---|
| Inside a word | 261,278 | p99.9 0.055 em. Widest: Travelers' letter-spaced capitals 0.05-0.06, EMC's em-dash 0.06-0.07, Hartford's ",X" 0.07-0.08 |
| **Nothing** | **0** | **0.08-0.10 em** |
| Words with no space glyph | 4 + 47 | 0.103 (the joined labels), 0.10-0.12 (Hartford's "n&", "&R") |
| Bullet then text | 8 | 0.137 (Chubb's "•Overview") |

0.09 sits in the empty band. Ink boxes were measured first and rejected: the two distributions overlap
(inside words p99.9 0.176 em, real spaces p1 0.145 em), and the digits "12" stand 0.226 em apart against
a joined word's 0.249, because a glyph's ink, unlike its advance, leaves out its side bearings.

Against the whole corpus the change alters 34 text items, every one a correction: the 2 joined labels,
9 x 2 Hartford "&" names, 3 Hartford title state lists, 8 Chubb bullets. No word is split.

## Rejected

**A text rule** (split where a lowercase letter meets a capital). It would have fixed the 2 labels
and broken 40+ real names in the same corpus: AmTrust, ezBOP, biBERK, ForeFront, CyberFirst, VoIP,
PremierSM. A rule that corrupts data while looking like it works is worse than the bug.

**Upgrading LiteParse.** 2.23.0 joins the same words.

## Watch

The threshold is a measurement of this corpus, not a property of PDFs. A carrier whose tracking or
word offsets fall inside 0.08-0.10 em would be read wrongly. To re-measure, take every consecutive
glyph pair on a line from `pypdfium2`'s `get_charbox(k, loose=True)`, divide the gap by the glyph's
loose height, and split the pairs by whether a space character lies between them (`docs/verify.md`).
