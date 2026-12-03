"""Download the real carrier guides the golden tests run on.

    uv run python -m ops.fetch_samples [--push]

With an object store configured (S3_ENDPOINT_URL, dev MinIO) each file is read from it first, under
GLOBAL/samples/, and `--push` copies verified files into it. The pinned hash is checked either way.

The Hartford's files are fetched from its Cloudinary origin host: its Akamai front (assets.thehartford.com,
the address the carrier publishes) drops non-browser clients.
They are third-party documents, so they are NOT committed: tests/fixtures/samples/ is gitignored
and the manifest (tests/golden/samples.json) pins each by URL, SHA-256 and fetch date. What IS committed
is the derived chunk JSON (tests/golden/expected/), the regression artifact; CI re-fetches and verifies. A changed file fails loudly:
that is a new edition and needs its golden expectations reviewed, not silently re-accepted.
"""

import asyncio
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

from core.config.settings import get_settings
from core.models.context import GLOBAL
from core.storage.s3 import S3Store

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "tests" / "golden" / "samples.json"
DEST = ROOT / "tests" / "fixtures" / "samples"


def _store() -> S3Store | None:
    """The dev object store (MinIO), when an endpoint is configured; None means fetch from the web."""
    settings = get_settings()
    return S3Store(settings) if settings.s3_endpoint_url else None


def _from_store(store: S3Store | None, name: str, sha256: str) -> bytes | None:
    """The store is tried first; whatever it returns must still match the pinned hash."""
    if store is None:
        return None
    try:
        data = asyncio.run(store.get(GLOBAL, f"samples/{name}"))
    except Exception:  # absent or unreachable: fall back to the carrier's site
        return None
    return data if hashlib.sha256(data).hexdigest() == sha256 else None


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    store = _store()
    bad = 0
    for name, meta in json.loads(MANIFEST.read_text()).items():
        target = DEST / name
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            data = _from_store(store, name, meta["sha256"])
            if data is None:
                with urllib.request.urlopen(meta["url"], timeout=60) as resp:  # noqa: S310 - pinned https URLs
                    data = resp.read()
            target.write_bytes(data)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        ok = digest == meta["sha256"]
        if (
            ok and store is not None and "--push" in sys.argv
        ):  # seed the store from the verified copy
            asyncio.run(store.put(GLOBAL, f"samples/{name}", target.read_bytes()))
        print(f"{'ok ' if ok else 'BAD'} {name} {digest[:12]}")
        bad += not ok
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
