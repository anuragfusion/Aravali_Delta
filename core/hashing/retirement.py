"""Absence is evidence only when independent (docs/04, ADR 0006). Pure.

A confirming crawl must be at least one crawl interval after the first, under the same parser
and normaliser versions. A different version restarts the count at 1 under the new version.
"""

from datetime import datetime

from core.models.ingest import AbsenceDecision, AbsencePolicy, LiveChunk, Versions


def advance_absence(
    chunk: LiveChunk,
    now: datetime,
    versions: Versions,
    policy: AbsencePolicy,
    is_upload: bool = False,
) -> AbsenceDecision:
    """What one successful crawl (including a 304 or an unchanged hash) says about a chunk that
    is absent. Callers never call this for a failed crawl."""
    if is_upload:  # a newer upload is an explicit revision, not a second sighting
        return AbsenceDecision("retire")
    first = AbsenceDecision("record", 1, now, versions.parser, versions.normaliser)
    if chunk.pending_retire_count == 0 or chunk.first_absent_at is None:
        return first
    if (chunk.absent_parser_version, chunk.absent_normaliser_version) != (
        versions.parser,
        versions.normaliser,
    ):
        return first  # an absence under another version confirms nothing
    if now - chunk.first_absent_at < policy.spacing:
        return AbsenceDecision("wait")  # two crawls minutes apart are one crawl counted twice
    count = chunk.pending_retire_count + 1
    if count >= policy.confirmations:
        return AbsenceDecision("retire", count)
    return AbsenceDecision(
        "record", count, chunk.first_absent_at, versions.parser, versions.normaliser
    )
