"""Gate 2 normalisation: remove what changes without the document changing.

Bump NORMALISER_VERSION whenever this changes: a different version resets a pending retirement
(docs/04) and a bump re-hashes everything, which needs an explicit re-baseline run.
"""

import re
import unicodedata

NORMALISER_VERSION = "n1"

_PRINTED_ON = re.compile(r"(?im)^\s*(printed|downloaded|generated|retrieved)\s+(on|at)\b.*$")
_PAGE_NUMBER = re.compile(r"(?im)^\s*(page\s+\d+(\s+of\s+\d+)?|-?\s*\d+\s*-?)\s*$")
_SESSION_PARAM = re.compile(
    r"(?i)([?&;])(sessionid|session_id|sid|jsessionid|phpsessid|token|utm_[a-z]+)=[^&\s#]*"
)
_SPACE = re.compile(r"[ \t ]+")
_BLANKS = re.compile(r"\n{2,}")


def normalise(text: str, *, boilerplate: frozenset[str] = frozenset()) -> str:
    """NFKC, drop page numbers, "printed on" lines, session ids in URLs and any caller-supplied
    boilerplate lines (nav, footers, rotating banners); collapse whitespace; keep order."""
    text = unicodedata.normalize("NFKC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = _SESSION_PARAM.sub("", text)
    text = _PRINTED_ON.sub("", text)
    text = _PAGE_NUMBER.sub("", text)
    drop = {line.strip().lower() for line in boilerplate}
    lines = [_SPACE.sub(" ", ln).strip() for ln in text.split("\n")]
    kept = [ln for ln in lines if ln.lower() not in drop]
    return _BLANKS.sub("\n", "\n".join(kept)).strip()
