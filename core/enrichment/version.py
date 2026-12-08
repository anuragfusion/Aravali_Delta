"""The enrichment code a chunk was enriched by (ADR 0044). Recorded on every chunk and every run.

Bump ENRICHMENT_VERSION whenever enrichment output changes for the same chunks: a jurisdiction rule, a
condition, an appetite mapping, a classifier prompt. A chunk written under another version is what an
operator's re-enrich takes up; without the bump, the fix reaches new documents only, and silently.
Read it as `version.ENRICHMENT_VERSION` at call time, never copied at import.
"""

# e1: the first recorded version (conditions and partial jurisdictions, ADR 0043)
# e2: a partial title chunk states its own partial scope instead of staying unknown (ADR 0043)
ENRICHMENT_VERSION = "e2"
