"""one source per URL per tenant, and the same bytes live under one source only (owner ruling 2026-12-07)

One concern: duplicate sources. Nothing stopped a guide being registered twice; every fact it states
then came back from two or more sources and, before ADR 0039, as a tie. Dev held 7 such duplicates,
made by re-ingesting one PDF under URLs that differed only by a fragment.

(a) `sources_one_per_url`: a fragment never reaches the server, so `…/guide.pdf` and
    `…/guide.pdf#retry1` are one resource. Sources without a URL (uploads) are not constrained, and
    neither is a disabled source: it serves nothing and is not crawled.
    VERIFY (docs/verify.md): an old SPA-style portal may serve different content per fragment.
(b) `documents_one_live_copy`: the same bytes (`raw_hash`) are live (not superseded) under at most one
    source of a tenant. The ingest checks first and refuses with `duplicate_bytes: already live under
    source <id>` (core/hashing/apply.py); this index is the backstop for any other writer.

Neither can be created while duplicates exist: dev is cleaned (ops/cleanup_dev_duplicates.py) first.
"""

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "CREATE UNIQUE INDEX sources_one_per_url ON sources_registry "
            "(tenant_id, split_part(url, '#', 1)) WHERE url IS NOT NULL AND status <> 'disabled'"
        )
    )
    op.execute(
        sa.text(
            "CREATE UNIQUE INDEX documents_one_live_copy ON documents (tenant_id, raw_hash) "
            "WHERE superseded_by IS NULL"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX documents_one_live_copy"))
    op.execute(sa.text("DROP INDEX sources_one_per_url"))
