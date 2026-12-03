"""Download the real carrier guides the golden tests run on.

    uv run python -m ops.fetch_samples

The Hartford's files are fetched from its Cloudinary origin host: its Akamai front (assets.thehartford.com,
the address the carrier publishes) drops non-browser clients.
They are third-party documents, so they are NOT committed: tests/fixtures/samples/ is gitignored
and the manifest (tests/golden/samples.json) pins each by URL, SHA-256 and fetch date. What IS committed
is the derived chunk JSON (tests/golden/expected/), the regression artifact; CI re-fetches and verifies. A changed file fails loudly:
that is a new edition and needs its golden expectations reviewed, not silently re-accepted.
"""

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "tests" / "golden" / "samples.json"
DEST = ROOT / "tests" / "fixtures" / "samples"


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    bad = 0
    for name, meta in json.loads(MANIFEST.read_text()).items():
        target = DEST / name
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(meta["url"], timeout=60) as resp:  # noqa: S310 - pinned https URLs
                target.write_bytes(resp.read())
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        ok = digest == meta["sha256"]
        print(f"{'ok ' if ok else 'BAD'} {name} {digest[:12]}")
        bad += not ok
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
