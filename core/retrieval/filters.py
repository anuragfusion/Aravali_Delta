"""Resolved filters. The caller resolves "Texas" to `US-TX` and "roofing" to a class code BEFORE
retrieval; this module only normalises and refuses what is not a code. A chunk whose jurisdiction
mode is `unknown` or `varies_unspecified` can never satisfy a jurisdiction filter (the rule itself
lives in the query: core/db/repositories/search.py `_where`)."""

from collections.abc import Iterable
from uuid import UUID

from core.models.search import Filters


def build_filters(
    jurisdictions: Iterable[str] = (),
    carrier_ids: Iterable[UUID] = (),
    class_codes: Iterable[str] = (),
) -> Filters:
    """Sorted and de-duplicated, so equal filters are equal (they feed the cache key). Class-code
    systems are upper case ("NAICS:238160"), as stored. Raises on anything that is not a code."""
    return Filters(
        tuple(sorted({j.strip().upper() for j in jurisdictions})),
        tuple(sorted(set(carrier_ids), key=str)),
        tuple(sorted({c.strip().upper() for c in class_codes})),
    )
