"""The tables reader's prompt and the JSON shape it must answer in (ADR 0058, T1).

Per grid table on a page: the value columns' headers as printed, and per row its label as printed and,
per column, what is printed in the cell: TEXT exactly as printed, or a MARK (a short visual hint, never
matched: code measures the mark, ADR 0055). The reply is untrusted data (invariant 12): every model is
closed (`extra="forbid"`), so a key it was not offered (a level, an appetite, a line code, a tenant, an
authority, a scope, a state) rejects the whole reply, never repaired. The model never gives a level.

A bad PART is dropped and counted by `cleaned()` / `dropped`, and the rest of the page is kept: a table
with no non-blank column (`no_columns`), a row with a blank label (`blank_label`), a cell naming a
column its table does not list (`unknown_column`), a cell with neither or both of text and mark
(`cell_not_one_value`). Code then checks every kept cell on the page (T2); nothing here trusts it.
"""

from collections import Counter
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.chunking.sections_schema import ask as ask  # the same delimited-data user turn

PROMPT_VERSION = "tables-v1"  # recorded with every call; a change is a new tables version (D4)

SYSTEM = (Path(__file__).parent / "prompts" / "tables-v1.txt").read_text(encoding="utf-8")


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _none_if_blank(v: str | None) -> str | None:
    return v if v is not None and v.strip() else None


class ReadCell(_Closed):
    column: str  # the column's header exactly as printed
    text: str | None = None  # what is printed in the cell, exactly
    mark: str | None = None  # a non-text mark: a hint for a person, never matched

    _blank = field_validator("text", "mark")(_none_if_blank)

    @property
    def is_one_value(self) -> bool:
        return (self.text is None) != (self.mark is None)


class ReadRow(_Closed):
    label: str  # the row's label exactly as printed
    cells: list[ReadCell] = Field(default_factory=list)


class ReadTable(_Closed):
    columns: list[str]  # the value columns' headers as printed, left to right
    rows: list[ReadRow] = Field(default_factory=list)


def _clean_table(t: ReadTable, n: Counter[str]) -> ReadTable | None:
    columns = [c for c in t.columns if c.strip()]
    if not columns:
        n["no_columns"] += 1
        return None
    known = {c.strip() for c in columns}
    rows = []
    for r in t.rows:
        if not r.label.strip():
            n["blank_label"] += 1
            continue
        cells = []
        for c in r.cells:
            if c.column.strip() not in known:
                n["unknown_column"] += 1
            elif not c.is_one_value:
                n["cell_not_one_value"] += 1
            else:
                cells.append(c)
        rows.append(ReadRow(label=r.label, cells=cells))
    return ReadTable(columns=columns, rows=rows)


class TablesReading(_Closed):
    tables: list[ReadTable] = Field(default_factory=list)

    def _cleaned(self) -> tuple["TablesReading", Counter[str]]:
        n: Counter[str] = Counter()
        kept = [c for t in self.tables if (c := _clean_table(t, n)) is not None]
        return TablesReading(tables=kept), n

    def cleaned(self) -> "TablesReading":
        return self._cleaned()[0]

    @property
    def dropped(self) -> dict[str, int]:
        return dict(self._cleaned()[1])
