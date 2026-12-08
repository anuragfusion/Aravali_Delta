"""Every enriched field says how it was found: {value, method, confidence, evidence_span}."""

from dataclasses import asdict, dataclass
from typing import Any, Literal

Method = Literal["deterministic", "pattern", "classifier", "llm", "human"]
# What a re-enrich carries from the live revision instead of re-deriving (ADR 0044): everything not
# produced by code. A model's output is not deterministic and a person's is not ours to redo.
CARRIED = frozenset({"classifier", "llm", "human"})


@dataclass(frozen=True)
class Prov:
    value: Any
    method: Method
    confidence: float
    evidence_span: str | None = None


def to_json(fields: dict[str, Prov]) -> dict[str, Any]:
    return {name: asdict(p) for name, p in fields.items()}
