"""Pages for the reader bake-off, and how a stopped run resumes. Pure: no network, no model.

The corpus is a directory made by `ops.export_corpus` (PDFs named by sha256 and a manifest.json), so
the bake-off runs from a laptop that has no object-store credentials."""

import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path


@dataclass(frozen=True)
class PageRef:
    carrier: str
    file: str
    sha: str
    page: int
    chars: int  # characters of text on the page: a page of under 200 is an image page
    w: float  # points
    h: float


def load_manifest(corpus: Path) -> list[PageRef]:
    docs = json.loads((corpus / "manifest.json").read_text())
    return [
        PageRef(d["carrier"], d["file"], d["sha"], p["n"], p["chars"], p["w"], p["h"])
        for d in docs
        for p in d["pages"]
    ]


def sample_pages(refs: list[PageRef], n: int, must: list[tuple[str, int]] = ()) -> list[PageRef]:  # type: ignore[assignment]
    """`n` pages, every carrier before a second page of any, evenly spaced inside a carrier, the same
    every time. `must` (file, page) pairs come first; one that is not in the corpus is an error."""
    first: list[PageRef] = []
    for file, page in must:
        hit = next((r for r in refs if r.file == file and r.page == page), None)
        if hit is None:
            raise LookupError(f"{file} page {page} is not in the corpus")
        first.append(hit)
    by_carrier: dict[str, list[PageRef]] = {}
    for r in sorted(refs, key=lambda r: (r.carrier, r.file, r.page)):
        by_carrier.setdefault(r.carrier, []).append(r)
    rounds: dict[int, list[PageRef]] = {}
    for rows in by_carrier.values():
        for i, r in enumerate(_spread(rows, n)):
            rounds.setdefault(i, []).append(r)
    order = [r for i in sorted(rounds) for r in rounds[i]]
    out = list(first)
    for r in order:
        if len(out) >= n:
            break
        if r not in out:
            out.append(r)
    return out[:n]


def _spread(rows: list[PageRef], n: int) -> list[PageRef]:
    """Up to `n` of `rows`, evenly spaced, in a fixed order."""
    if len(rows) <= n:
        return rows
    return [rows[i * len(rows) // n] for i in range(n)]


def call_key(model: str, variant: str, ref: PageRef, repeat: int) -> str:
    return f"{model}|{variant}|{ref.sha}|{ref.page}|{repeat}"


def load_done(calls: Path) -> tuple[set[str], Decimal]:
    """The calls already in the file and what they cost: a resumed run pays for none twice, and the
    budget is for the whole study."""
    done: set[str] = set()
    spent = Decimal(0)
    if not calls.exists():
        return done, spent
    for line in calls.read_text().splitlines():
        r = json.loads(line)
        done.add(f"{r['model']}|{r['variant']}|{r['sha']}|{r['page']}|{r['repeat']}")
        spent += Decimal(str(r.get("cost_usd", 0)))
    return done, spent
