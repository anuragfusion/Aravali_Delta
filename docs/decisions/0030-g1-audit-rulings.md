# ADR 0030: rulings from the Phase G1 audit (2026-12-07)

Status: **accepted by the owner, 2026-12-07.** Built the same day, tests first.

1. **`cache_token` covers what the search could return, not what resolution resolved.** The token took
   epochs only for resolved carriers while the chunk search, with no carrier named, spans all of GLOBAL.
   A carrier republishing moved only `GLOBAL:{carrier}`: the token stayed and FBSPL AI served stale
   chunks, silently. Now an unnarrowed search reads every `GLOBAL:*` epoch.
2. **The token is keyed (HMAC with a server secret).** `docs/03` said it "never exposes GLOBAL's raw
   counters"; it was an unsalted SHA-256 of small integers, which can be ground back to them. The doc made
   a claim nothing enforced, the same pattern as the never-deleted list (ADR 0029 item 20): a doc claim
   needs a test. `test_the_token_is_keyed_with_a_server_secret...` is that test.
3. **Every chunk and every appetite row carries a required `placement` note** (`resolved`, or
   `not_evaluated` with `no_carrier` / `outside_resolution` / `truncated`). Not optional: an absent field
   is how the invariant 13 hole reopens. Full placement is not repeated per chunk; carriers outside
   resolution have no data, which is the point, and the reason says why.
4. **A carrier with any matching evidence cannot disappear from the response** (docs/07). With no line and
   no row, a covering chunk gives a `scope_unresolved` gap that cites it. Absence and "nothing
   established" are different outputs.
5. **A cited chunk retired between the deciding read and the citing read keeps its verdict and is marked
   `retired`** (no citation fields). The alternative (dropping the verdict) was equally valid; this one
   is chosen because the verdict was true when decided and the mark is visible. Never uncited, never silent.
6. **Truncation keeps everything else resolution found** (`with_truncation` uses `replace`).
7. **`citation` carries the document's `effective_date`** and whether it was inferred; a verdict's
   citation is returned whatever `include_global` is; the flag shortens the chunk list only.
