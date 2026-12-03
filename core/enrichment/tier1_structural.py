"""Tier 1: fields that come from the source or the parser, with no reading of the text."""

import re

from core.enrichment.provenance import Prov
from core.enrichment.reference import Context
from core.models.ingest import IncomingChunk


def structural(chunk: IncomingChunk, ctx: Context) -> dict[str, Prov]:
    out: dict[str, Prov] = {}
    if chunk.page_start is not None:
        out["page_start"] = Prov(chunk.page_start, "deterministic", 1.0)
    if ctx.country:
        out["country"] = Prov(ctx.country, "deterministic", 1.0)
    return out


def lexical_text(stable_path: str, text: str) -> str:
    """The lexical field, lower-cased with punctuation removed. Built here, never by a model."""
    return " ".join(re.sub(r"[^\w]+", " ", f"{stable_path} {text}".lower()).split())


def bm25_text(chunk: IncomingChunk) -> str:
    """The lexical field for a chunk (see embed.lexical_text)."""
    return lexical_text(chunk.stable_path, chunk.text)
