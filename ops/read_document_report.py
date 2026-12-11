"""What ops.read_document prints. Counts always; row and legend lines only with --show-rows."""

import sys

from core.enrichment.read_document import DocumentRead


def print_counts(out: DocumentRead) -> None:
    print(f"reader_version: {out.reader_version}\ncounts: {dict(out.counts)}")
    print(f"failures: {dict(out.failures)}\nunread_pages: {list(out.unread_pages)}")
    print(f"legend_entries: {len(out.legend)}")


def print_parser(derived: str, stored: str) -> None:
    print(f"parser_version: {derived}\nstored_parser_version: {stored}")
    if derived != stored:
        msg = (
            f"WARNING: PARSER VERSION DIFFERS ({derived} vs {stored}): these shadow numbers are "
            "on DERIVED chunks, the live ones will be on STORED chunks; not comparable"
        )
        print(msg)
        print(msg, file=sys.stderr)


def print_rows(out: DocumentRead) -> None:
    seen: set[str] = set()
    for _, drafts in out.rows:
        for r in drafts.rows:
            d = r.draft
            line = (
                f"page={d.page} class={d.class_label} lob={d.lob_code} "
                f"level={d.appetite} "
                f"why={r.review_reason} source={r.level_source} heading={r.heading}"
            )
            if line not in seen:  # the same row can sit in several chunks of a page
                seen.add(line)
                print(line)
    for c in out.legend:
        print(
            f"page={c.page} kind={c.kind} mark={c.mark} hint={c.mark_is_hint} wording={c.wording}"
        )
