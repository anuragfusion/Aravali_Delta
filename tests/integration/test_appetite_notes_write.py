"""Notes and exclusions on a written row (ADR 0046): a read exclusion reaches the row as
`explicit_exclusion`, an unresolved note and a disclaimer are stored apart from conditions, and the
statement read back carries them in their own fields. Fictitious ids and text."""

from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.appetite import insert_appetite_rows
from core.db.repositories.resolution_inputs import fetch_statements
from core.models.appetite import Condition
from tests.factories import GLOBAL, make_carrier, make_chain
from tests.integration.test_appetite_rows_write import DRAFT, _lobs, _new

pytestmark = pytest.mark.integration


async def _written(engines: Any, draft: Any, **chunk_over: Any) -> list[Any]:
    await _lobs(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        source, _, chunk_id = await make_chain(s, GLOBAL)
        new = _new(chunk_id, source, "live", **chunk_over)
        new = replace(new, chunk=replace(new.chunk, appetite=(draft,)))
        await insert_appetite_rows(s, new, carrier)
        return await fetch_statements(s, [carrier], ["US-TX"], "BOP", "Class A", date(2026, 6, 1))


async def test_a_read_exclusion_is_written_as_explicit_exclusion_and_read_back(
    engines: Any,
) -> None:
    """Row 14's shape: the exclusion was read from the page and kept on the chunk, then never reached
    the row. It is a row now, and resolution sees the state it names."""
    (st,) = await _written(engines, replace(DRAFT, excluded=("US-TX",)))
    assert st.coverage == "unresolved" and st.excluded == ("US-TX",) and st.jurisdiction is None


async def test_an_unresolved_note_and_a_disclaimer_are_stored_apart_from_conditions(
    engines: Any,
) -> None:
    note = Condition("note_names_another_line", "*Quote monoline GL.", "GL")
    (st,) = await _written(engines, replace(DRAFT, unresolved=(note,), disclaimers=("Varies.",)))
    assert st.conditions == () and st.unresolved == (note,)
    assert st.disclaimers == (Condition("document_disclaimer", "Varies."),)


async def test_a_row_written_before_notes_existed_reads_back_with_none(engines: Any) -> None:
    (st,) = await _written(engines, DRAFT)
    assert st.unresolved == () and st.disclaimers == () and st.excluded == ()


@pytest.mark.parametrize(
    "note",
    [
        Condition("star_without_note", ""),  # no target line, no text
        Condition("several_star_notes", "*A. *B."),  # no target line
        Condition("note_names_another_line", "*Quote monoline GL.", "GL"),
    ],
)
async def test_an_unresolved_note_with_no_target_line_is_never_dropped_by_the_stored_shape(
    engines: Any, note: Condition
) -> None:
    """`target_lob` None is left out of the stored JSON so old and new rows read the same (ADR 0044).
    That must drop the KEY only, never the note: kind and text are kept, even an empty text."""
    (st,) = await _written(engines, replace(DRAFT, unresolved=(note,)))
    assert st.unresolved == (note,)


async def test_a_row_note_is_stored_and_read_back_as_a_condition(engines: Any) -> None:
    note = Condition("row_note", "note-x applies to this class.")
    (st,) = await _written(engines, replace(DRAFT, row_note=note))
    assert st.conditions == (note,) and st.unresolved == () and st.disclaimers == ()
