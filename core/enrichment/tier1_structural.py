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


def bm25_text(chunk: IncomingChunk) -> str:
    """The lexical field: the heading chain and the text, lower-cased with punctuation removed.
    Built here, never by a model."""
    raw = f"{chunk.stable_path} {chunk.text}".lower()
    return " ".join(re.sub(r"[^\w]+", " ", raw).split())
