"""Shared bake-off helpers: the `bakeoff-*` aliases in ops/litellm/config.yaml, their price info and
a call's charge (used by ops.bakeoff_run, ops.bakeoff_sections, ops.read_documents_batch).

The first prototype here scored models against the pattern chunker's cells; that truth went with the
pattern code (ADR 0056), so only the helpers remain."""

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from core.models.spend import SpendRecord

SAMPLES = Path("tests/fixtures/samples")
PAGES = {  # (file, page): chosen where the golden cells are plentiful and the legends differ
    ("amtrust-small-business-appetite-guide-mkt6404.pdf", 1): "AmTrust small",
    ("amtrust-small-business-appetite-guide-mkt6404.pdf", 2): "AmTrust small",
    ("travelers-select-accounts-appetite-guide.pdf", 7): "Travelers",
    ("travelers-select-accounts-appetite-guide.pdf", 10): "Travelers",
    ("cna-small-business-2026-appetite-guide.pdf", 2): "CNA",
    ("cna-small-business-2026-appetite-guide.pdf", 3): "CNA",
    ("chubb-small-business-appetite-guide-2024.pdf", 1): "Chubb 2024",
    ("biberk-appetite-guide-commercial-lines-2021.pdf", 1): "biBERK",
    ("biberk-appetite-guide-commercial-lines-2021.pdf", 3): "biBERK",
    ("amtrust-bop-appetite-guide-mkt6424.pdf", 2): "AmTrust BOP",
    ("amtrust-bop-appetite-guide-mkt6424.pdf", 4): "AmTrust BOP",
    ("chubb-access-small-business-appetite-guide-2026.pdf", 1): "Chubb Access",
}
# When a model's gateway cost is 0 (not in LiteLLM's price map) this worst-case rate is charged, so the
# budget can only be over-counted, never under-counted. USD per million tokens.
FALLBACK_IN, FALLBACK_OUT = Decimal("3"), Decimal("15")


def aliases() -> list[str]:
    cfg = yaml.safe_load(Path("ops/litellm/config.yaml").read_text())
    return [m["model_name"] for m in cfg["model_list"] if m["model_name"].startswith("bakeoff-")]


def model_info() -> dict[str, dict[str, Any]]:
    """Per alias facts about a provider (`text_only`, `max_output_tokens`): data in the config, not code."""
    cfg = yaml.safe_load(Path("ops/litellm/config.yaml").read_text())
    return {
        m["model_name"]: m.get("model_info") or {}
        for m in cfg["model_list"]
        if m["model_name"].startswith("bakeoff-")
    }


@dataclass
class Call:
    model: str
    file: str
    page: int
    repeat: int
    ok: bool
    error: str | None
    seconds: float
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    golden_n: int
    read_n: int
    matched: int
    rejected: int
    findings: list[str]
    legend: list[str]
    statements: list[list[str]]


def _charge(rec: SpendRecord | None) -> Decimal:
    if rec is None:
        return Decimal(0)
    if rec.cost > 0:
        return rec.cost
    return (rec.prompt_tokens * FALLBACK_IN + rec.completion_tokens * FALLBACK_OUT) / 1_000_000
