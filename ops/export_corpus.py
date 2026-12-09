"""Write the live corpus to a directory the reader bake-off can read without object-store credentials.

    # in the worker container (it holds the credentials): documents whose bytes are in the store
    python -m ops.export_corpus LIVE.txt OUT --store
    # on the laptop: the rest, from the committed sample PDFs whose sha256 is the document's raw_hash
    uv run python -m ops.export_corpus LIVE.txt OUT --fixtures tests/fixtures/samples

LIVE.txt has one live document per line: `source_id|raw_hash|carrier|file name`. OUT gets one PDF per
document, named by its hash, and manifest.json (carrier, file, hash, and per page: characters, size).
A document a run cannot find is listed as missing, never silently left out. Fetches nothing from the
web and calls no model."""

import argparse
import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from pathlib import Path

import pypdfium2 as pdfium  # type: ignore[import-untyped]

Fetch = Callable[[str, str], Awaitable[bytes | None]]


def _pages(data: bytes) -> list[dict[str, float | int]]:
    pdf = pdfium.PdfDocument(data)
    out = []
    for i in range(len(pdf)):
        page = pdf[i]
        w, h = page.get_size()
        out.append({"n": i + 1, "chars": page.get_textpage().count_chars(), "w": w, "h": h})
    return out


async def export(lines: list[str], out: Path, fetch: Fetch) -> tuple[int, list[str]]:
    """Add every document `fetch` can find to OUT. Returns (added, missing file names)."""
    out.mkdir(parents=True, exist_ok=True)
    path = out / "manifest.json"
    manifest = json.loads(path.read_text()) if path.exists() else []
    have = {d["sha"] for d in manifest}
    added, missing = 0, []
    for line in lines:
        sid, sha, carrier, name = line.split("|")
        if sha in have:
            continue
        data = await fetch(sid, sha)
        if data is None:
            missing.append(name)
            continue
        (out / f"{sha}.pdf").write_bytes(data)
        manifest.append({"carrier": carrier, "file": name, "sha": sha, "pdf": f"{sha}.pdf",
                         "pages": _pages(data)})  # fmt: skip
        have.add(sha)
        added += 1
    path.write_text(json.dumps(manifest))
    return added, missing


def fixtures_fetch(root: Path) -> Fetch:
    """Bytes from committed sample PDFs, found by the sha256 of their content."""
    by_hash = {hashlib.sha256(p.read_bytes()).hexdigest(): p for p in sorted(root.rglob("*.pdf"))}

    async def fetch(_sid: str, sha: str) -> bytes | None:
        hit = by_hash.get(sha)
        return hit.read_bytes() if hit else None

    return fetch


def store_fetch() -> Fetch:
    from core.config.settings import get_settings
    from core.storage.s3 import S3Store

    store = S3Store(get_settings())

    async def fetch(sid: str, sha: str) -> bytes | None:
        try:
            return await store.get("GLOBAL", f"corpus/{sid}/{sha}.pdf")
        except Exception:  # a missing object is a result, not a crash
            return None

    return fetch


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("live", type=Path)
    p.add_argument("out", type=Path)
    how = p.add_mutually_exclusive_group(required=True)
    how.add_argument("--store", action="store_true")
    how.add_argument("--fixtures", type=Path)
    a = p.parse_args()
    fetch = store_fetch() if a.store else fixtures_fetch(a.fixtures)
    added, missing = asyncio.run(export(a.live.read_text().splitlines(), a.out, fetch))
    print(f"added {added}; not found here: {len(missing)}")
    for name in missing:
        print("  missing:", name)


if __name__ == "__main__":
    main()
