"""What a tenant supplies for a catalog model, validated before anything leaves the process.

Nothing here is logged or returned: `ModelCredentials.__repr__` hides the key, and error messages
name fields, never values.
"""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from pydantic import SecretStr

from core.config.catalog import CatalogEntry
from core.llm.errors import InvalidCredentialsError

_DEPLOYMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_REGION = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d$")
_API_VERSION = re.compile(r"^\d{4}-\d{2}-\d{2}(-preview)?$")
_KEY_MIN, _KEY_MAX = 8, 4096


@dataclass(frozen=True)
class ModelCredentials:
    api_key: SecretStr
    api_base: str | None = None
    api_version: str | None = None
    deployment: str | None = None
    aws_region_name: str | None = None

    def __repr__(self) -> str:
        return "ModelCredentials(***)"


def _check_key(key: str) -> None:
    if not _KEY_MIN <= len(key) <= _KEY_MAX or any(c.isspace() for c in key):
        raise InvalidCredentialsError("api_key: wrong length or contains whitespace")


def _check_base(base: str, suffix: str) -> None:
    parts = urlsplit(base)
    host = parts.hostname or ""
    ok = (
        parts.scheme == "https"
        and host.endswith(suffix)
        and len(host) > len(suffix)
        and parts.username is None
        and parts.port in (None, 443)
        and parts.path in ("", "/")
        and not parts.query
    )
    if not ok:
        raise InvalidCredentialsError(f"api_base: must be https://<name>{suffix}")


_PATTERNS = {
    "deployment": (_DEPLOYMENT, "deployment: letters, digits, '.', '_' or '-' only"),
    "aws_region_name": (_REGION, "aws_region_name: not a region like us-east-1"),
    "api_version": (_API_VERSION, "api_version: expected YYYY-MM-DD or YYYY-MM-DD-preview"),
}


def validate_credentials(entry: CatalogEntry, creds: ModelCredentials) -> None:
    """Exactly the fields the catalog entry asks for, each well-formed. Raises on the first fault."""
    supplied = {
        name
        for name in ("api_key", "api_base", "api_version", "deployment", "aws_region_name")
        if getattr(creds, name) not in (None, "")
        and not (name == "api_key" and not creds.api_key.get_secret_value())
    }
    missing, extra = set(entry.fields) - supplied, supplied - set(entry.fields)
    if missing or extra:
        raise InvalidCredentialsError(
            f"fields: missing {sorted(missing)}, not allowed for this model {sorted(extra)}"
        )
    _check_key(creds.api_key.get_secret_value())
    if creds.api_base is not None and entry.api_base_suffix:
        _check_base(creds.api_base, entry.api_base_suffix)
    for name, (pattern, message) in _PATTERNS.items():
        value = getattr(creds, name)
        if value is not None and not pattern.match(value):
            raise InvalidCredentialsError(message)
