"""The cache key's inputs, as a type. Invariant 14: caches are keyed on RESOLVED filters, never on
embedding similarity alone, and always on the corpus epochs that were read (docs/06).

Every field is required and has no default, so a caller cannot forget one. Dropping any of them
is a silent staleness or leakage bug (docs/06: tenant, submission_profile_version,
authority_context and retrieval_config_version each have a story). The digest is built here and
only here: `cache_key` accepts nothing else.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass

from core.models.context import GLOBAL

SUBMISSION_ERR = "submission_id and submission_profile_version are set together or not at all"


def _sorted(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(sorted(set(values)))


@dataclass(frozen=True)
class CacheKeyInputs:
    query_hash: str  # hash of the NORMALISED question, never the raw string
    jurisdictions: tuple[str, ...]  # resolved
    carrier_ids: tuple[str, ...]  # resolved
    lob_codes: tuple[str, ...]  # resolved
    class_codes: tuple[str, ...]  # resolved, "system:code"
    include_global: bool
    include_unconfirmed: bool  # ADR 0059: a flag-on answer never serves a flag-off request
    k: int
    order: str  # ADR 0083: "state" | "topic": the same chunks in another order are another answer
    submission_id: str | None
    submission_profile_version: str | None
    tenant_group_scope: tuple[str, ...]  # group ids whose sharing is enabled
    authority_context: str  # the tenant's live SOP rule-set version
    epochs: Mapping[str, int]  # corpus_epoch of every scope actually read
    retrieval_config_version: str

    def __post_init__(self) -> None:
        for name in (
            "jurisdictions",
            "carrier_ids",
            "lob_codes",
            "class_codes",
            "tenant_group_scope",
        ):
            object.__setattr__(self, name, _sorted(getattr(self, name)))
        object.__setattr__(self, "epochs", dict(sorted(self.epochs.items())))
        if not self.query_hash or not self.authority_context or not self.retrieval_config_version:
            raise ValueError(
                "query_hash, authority_context and retrieval_config_version are required"
            )
        if (self.submission_id is None) != (self.submission_profile_version is None):
            raise ValueError(SUBMISSION_ERR)
        if not self.epochs or any(v < 0 for v in self.epochs.values()):
            raise ValueError("epochs must name every scope read, each >= 0")
        if self.include_global and not any(k.startswith(f"{GLOBAL}:") for k in self.epochs):
            raise ValueError("include_global needs a GLOBAL:* epoch in the key")

    def digest(self) -> str:
        payload = {k: getattr(self, k) for k in self.__dataclass_fields__ if k != "_norm"}
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode()).hexdigest()
