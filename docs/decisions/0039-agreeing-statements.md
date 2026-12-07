# ADR 0039: statements that say the same thing are one answer, not a tie

Status: owner ruling 2026-12-07. Tests first, built.

## Problem

Three identical statements (same value, same date, same scope) reached step 5 of docs/07 and came out
`unresolved between s1, s2, s3`. In dev every fact was `unresolved` because each guide had been
ingested two to five times; the held-back Part A then passed 25/25 vacuously, since nothing could
ever be asserted. In production the same fact in two documents is normal (a state guide and the
national guide), and `unresolved` there is a wrong answer, not a cautious one.

## Decision

After steps 1–4, if every statement left has the same axis, value, hedge, exclusions and program, the
level decides: the winner is the one with the smallest `statement_id` (deterministic), the rest are
`agreeing`, and all of them are the verdict's `basis` and are cited (invariant 11). Statements that
differ in any of those stay `unresolved`, as before. A beaten statement stays a loser.

This fix comes BEFORE the dev duplicate cleanup and the `sources_registry` uniqueness constraint, so
it is proven on its own: after the cleanup the symptom would hide, not be fixed.

Five older unit tests used two identical statements as their example of a tie; their second statement
now excludes a state, so the tie they test is a real disagreement. None was deleted.

Tests: tests/unit/test_resolution_agreeing.py.
