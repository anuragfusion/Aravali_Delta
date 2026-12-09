"""The rows guard (ADR 0048, owner ruling 2026-12-09): three bands, not one threshold.

  first ingest, no rows               flag  `no_rows`         (nothing to compare with: a delta never fires)
  rows fell under the ratio           flag  `rows_dropped`    (ops view)
  a document that had rows, none now  HALT  `rows_vanished`   (a guide with no class in it is not a guide:
                                                               the reader broke, the carrier did not change)

The halt is not lifted by a release: a release lifts the 30% fraction only (invariant 3).
"""

from core.models.ingest import HaltForReview

HALT_VERDICTS = frozenset({"rows_vanished"})


def rows_verdict(prev: int | None, now: int, ratio: float) -> str:
    """`prev` is None for a first ingest or a document that never recorded a count (NULL is not zero)."""
    if now == 0:
        return "rows_vanished" if prev else "no_rows"
    if prev and now < prev * ratio:
        return "rows_dropped"
    return "ok"


def check_rows_halt(prev: int | None, now: int, ratio: float) -> None:
    if rows_verdict(prev, now, ratio) in HALT_VERDICTS:
        raise HaltForReview(
            f"rows_vanished: the previous reading yielded {prev} appetite rows, this one yields none",
            {"rows_before": int(prev or 0), "rows_after": now},
        )
