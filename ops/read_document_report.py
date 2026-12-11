"""What ops.read_document prints. Counts always; row and legend lines only with --show-rows."""

import sys

from core.enrichment.read_document import DocumentRead
from core.enrichment.sections_rows import NO_LINE


def print_counts(out: DocumentRead, prompt: str) -> None:
    print(f"prompt: {prompt}\nreader_version: {out.reader_version}\ncounts: {dict(out.counts)}")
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
                f"{'' if r.lob_source is None else f'lob_source={r.lob_source} '}"
                f"level={d.appetite} "
                f"why={r.review_reason} source={r.level_source} heading={r.heading}"
            )
            if line not in seen:  # the same row can sit in several chunks of a page
                seen.add(line)
                print(line)
    nope: set[tuple[int, str, str]] = set()
    for chunk, drafts in out.rows:  # a class with no row, once per page (the no_line count)
        for u in drafts.unverified:
            key = (chunk.page_start or 0, u.text, u.reason)
            if u.kind == "class" and u.reason == NO_LINE and key not in nope:
                nope.add(key)
                print(f"page={key[0]} class={u.text} NO ROW why={u.reason}")
    for c in out.legend:
        print(
            f"page={c.page} kind={c.kind} mark={c.mark} hint={c.mark_is_hint} wording={c.wording}"
        )
