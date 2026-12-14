"""The sections reader's prompt and the JSON shape it must answer in (owner plan 2026-12-10, Day 0).

A page is a list of sections; each has a heading (or none), the classes printed under it and the
conditions printed under it. The reply is untrusted data (invariant 12): it may name headings, classes,
conditions and what it is unsure of, and NOTHING else. It never gives a level, a tenant, an authority,
a scope or a state: every model is closed (`extra="forbid"`), so a key it was not offered is off-schema
and the whole reply is rejected, never repaired. What survives is decided in code, against the page.

`heading` is null when the page prints none. That is a first-class answer: the share of null headings
is what says whether a heading gives a level at all. A model that is unsure says so in `uncertain`,
with why; that is stored, never dropped.

Two kinds of fault, two answers (owner 2026-12-10). A key the model was not offered breaks its limits:
the whole reply is rejected. A blank label, condition or doubt is one bad part: `cleaned()` drops that
entry, `dropped_blank` counts it for the report, and the rest of the page stays. Blank is only ever
dropped here, never filled in.
"""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

PROMPT_VERSION = "sections-v2"  # recorded with every call; a change is a new reader version

SYSTEM = (Path(__file__).parent / "prompts" / "sections-v2.txt").read_text(encoding="utf-8")
# v3 adds `line_of_business` (printed text, verified on the page in code); v2 stays the default.
PROMPT_VERSION_V3 = "sections-v3"
SYSTEM_V3 = (Path(__file__).parent / "prompts" / "sections-v3.txt").read_text(encoding="utf-8")
# v4 = v3 + a stronger, example-backed rule for a qualifier printed inside a class label (row_conditions).
PROMPT_VERSION_V4 = "sections-v4"
SYSTEM_V4 = (Path(__file__).parent / "prompts" / "sections-v4.txt").read_text(encoding="utf-8")
# v5 = v4 + a list heading ("Prohibited Classes") is the heading, never the page title or product above it
# (owner ruling 2026-12-14, ADR 0053 addendum A2).
PROMPT_VERSION_V5 = "sections-v5"
SYSTEM_V5 = (Path(__file__).parent / "prompts" / "sections-v5.txt").read_text(encoding="utf-8")
# v6 = v5 without "two such lists are two sections", which split grids by column; a table whose columns
# are lines of business is one section (owner ruling 2026-12-14, ADR 0053 addendum A2).
PROMPT_VERSION_V6 = "sections-v6"
SYSTEM_V6 = (Path(__file__).parent / "prompts" / "sections-v6.txt").read_text(encoding="utf-8")
PROMPTS: dict[str, str] = {
    PROMPT_VERSION: SYSTEM,
    PROMPT_VERSION_V3: SYSTEM_V3,
    PROMPT_VERSION_V4: SYSTEM_V4,
    PROMPT_VERSION_V5: SYSTEM_V5,
    PROMPT_VERSION_V6: SYSTEM_V6,
}


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReadClass(_Closed):
    label: str
    printed_status: str | None = None  # the words printed beside the class; a blank is null

    @field_validator("printed_status")
    @classmethod
    def _blank_status_is_none(cls, v: str | None) -> str | None:
        return v if v is not None and v.strip() else None


class ReadCondition(_Closed):
    text: str


class ReadRowCondition(_Closed):
    class_label: str
    text: str


class ReadSection(_Closed):
    heading: str | None = None
    line_of_business: str | None = None  # the line as PRINTED on the page; null when not printed
    classes: list[ReadClass] = Field(default_factory=list)
    conditions: list[ReadCondition] = Field(default_factory=list)
    row_conditions: list[ReadRowCondition] = Field(default_factory=list)

    @field_validator("heading", "line_of_business")
    @classmethod
    def _blank_heading_is_none(cls, v: str | None) -> str | None:
        return v if v is not None and v.strip() else None


def _row_ok(r: ReadRowCondition) -> bool:
    return bool(r.class_label.strip() and r.text.strip())


class Unsure(_Closed):
    text: str
    why: str  # may be blank: a doubt is kept even when its reason was not given


class SectionsReading(_Closed):
    sections: list[ReadSection] = Field(default_factory=list)
    uncertain: list[Unsure] = Field(default_factory=list)

    @property
    def dropped_blank(self) -> int:
        """Entries `cleaned()` would drop: blank labels, blank (row) conditions, doubts with no text."""
        n = sum(not c.label.strip() for s in self.sections for c in s.classes)
        n += sum(not c.text.strip() for s in self.sections for c in s.conditions)
        n += sum(not _row_ok(r) for s in self.sections for r in s.row_conditions)
        return n + sum(not u.text.strip() for u in self.uncertain)

    def cleaned(self) -> "SectionsReading":
        """The reading without its blank entries; a section keeps its heading when it empties."""
        return SectionsReading(
            sections=[
                ReadSection(
                    heading=s.heading,
                    line_of_business=s.line_of_business,
                    classes=[c for c in s.classes if c.label.strip()],
                    conditions=[c for c in s.conditions if c.text.strip()],
                    row_conditions=[r for r in s.row_conditions if _row_ok(r)],
                )
                for s in self.sections
            ],
            uncertain=[u for u in self.uncertain if u.text.strip()],
        )


def ask(page_text: str) -> str:
    """The user turn: the page's words as delimited data. A closing delimiter inside the text is
    defused, so the page cannot end its own data block."""
    safe = page_text.replace("</data>", "< /data>").replace("<data>", "< data>")
    return f"Read this page.\n<data>\n{safe}\n</data>"
