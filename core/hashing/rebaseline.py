"""Is this run a re-baseline at all (ADR 0040)? Pure.

A re-baseline is the SAME bytes read again under a new parser, normaliser or reader version: the carrier changed
nothing, we did. That is the only reason it may skip the 30% halt (invariant 3), so a run that asks for
the mode without meeting it is refused, never quietly applied as a normal run: a changed document would
otherwise slip past the halt, and a re-run under the same versions would be a halt bypass with no reason.
"""

from core.models.ingest import DocumentRow, IngestRequest, SourceRow, Versions


def rebaseline_refusal(
    req: IngestRequest,
    source: SourceRow,
    latest: DocumentRow | None,
    last: Versions | None,
    last_reader: str | None = None,
) -> str | None:
    """The refusal code, or None when the run is a re-baseline. `last` is the versions of the last run
    that wrote chunks for the source, `last_reader` its page-reader version (invariant 3: a parser,
    normaliser or reader version change is a re-baseline; ADR 0052)."""
    # The halt is reviewed first; once a person approves it, its verified release may run.
    if source.status == "halted" and req.release_of is None:
        return "rebaseline_source_halted"
    if source.status == "disabled":
        return "rebaseline_source_disabled"  # it serves nothing; a re-read would bring it back live
    if latest is None or last is None:
        return "rebaseline_no_document"
    if req.raw_hash != latest.raw_hash:
        return "rebaseline_bytes_changed"
    now = (req.parser_version, req.normaliser_version, req.reader_version)
    if now == (last.parser, last.normaliser, last_reader):
        return "rebaseline_same_versions"
    return None
