"""The legend reader's prompt and the JSON shape it must answer in (ADR 0038 addendum f).

A legend entry is a mark, the printed words it means and the printed line that says so. The reply is
untrusted data (invariant 12): every model is closed (`extra="forbid"`), so a key it was not offered
(a level, a status, a class, a tenant, an authority, a scope, a state) rejects the whole reply, never
repaired. The model never gives or suggests a level: that is decided later, by a person.

A blank mark is null and the entry stays (the mark may be a picture). An entry with blank wording or
evidence is one bad part: `cleaned()` drops it and `dropped_blank` counts it.
"""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.chunking.sections_schema import ask as ask  # the same delimited-data user turn

PROMPT_VERSION = "legend-v1"  # recorded with every call; a change is a new reader version

SYSTEM = (Path(__file__).parent / "prompts" / "legend-v1.txt").read_text(encoding="utf-8")


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReadLegendEntry(_Closed):
    mark: str | None = None
    wording: str
    evidence: str

    @field_validator("mark")
    @classmethod
    def _blank_mark_is_none(cls, v: str | None) -> str | None:
        return v if v is not None and v.strip() else None

    @property
    def is_blank(self) -> bool:
        return not (self.wording.strip() and self.evidence.strip())


class LegendReading(_Closed):
    legend: list[ReadLegendEntry] = Field(default_factory=list)

    @property
    def dropped_blank(self) -> int:
        return sum(e.is_blank for e in self.legend)

    def cleaned(self) -> "LegendReading":
        return LegendReading(legend=[e for e in self.legend if not e.is_blank])
