"""level-2 facts need a human-confirmed source chunk (invariant 19, ADR 0012, option b)

A CHECK cannot look at another table, so the rule is a composite foreign key:
  chunk_ledger.is_confirmed (generated from confirmed_by) is part of a unique key, and each fact
  row carries `source_confirmed` and `authority_type` that must MATCH its chunk's. A live
  level-2 fact therefore cannot exist unless its chunk was confirmed, and a chunk cannot be
  un-confirmed while a fact relies on it. Quarantined facts carry rank 50 but are not `live`,
  and resolution reads only `state = 'live'`.

The ingest roles can neither insert nor update the confirmation columns: confirming is a human
act through a reviewer path (service role for now).
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

FACTS = ("carrier_jurisdiction_status", "appetite_rows")
ROLES = ("aravali_tenant", "aravali_global")

LEDGER = """
ALTER TABLE chunk_ledger
  ADD COLUMN confirmed_by TEXT,
  ADD COLUMN confirmed_at TIMESTAMPTZ,
  ADD COLUMN is_confirmed BOOLEAN GENERATED ALWAYS AS (confirmed_by IS NOT NULL) STORED,
  ADD CONSTRAINT chunk_confirmation_pair CHECK ((confirmed_by IS NULL) = (confirmed_at IS NULL)),
  ADD CONSTRAINT chunk_level2_live_needs_confirmation
    CHECK (authority_type <> 'carrier_to_agency' OR state <> 'live' OR is_confirmed),
  ADD CONSTRAINT chunk_ledger_confirmation_key
    UNIQUE (chunk_id, tenant_id, authority_type, is_confirmed);
"""


def _fact(table: str) -> str:
    return f"""
ALTER TABLE {table}
  ADD COLUMN state TEXT NOT NULL DEFAULT 'quarantined' CHECK (state IN ('live','quarantined')),
  ADD COLUMN source_confirmed BOOLEAN NOT NULL DEFAULT false,
  ADD CONSTRAINT {table}_level2_live_needs_confirmed_chunk
    CHECK (state <> 'live' OR authority_type = 'carrier_published' OR source_confirmed),
  ADD CONSTRAINT {table}_source_authority_fk
    FOREIGN KEY (source_chunk_id, tenant_id, authority_type, source_confirmed)
    REFERENCES chunk_ledger (chunk_id, tenant_id, authority_type, is_confirmed);
ALTER TABLE {table} ALTER COLUMN state DROP DEFAULT, ALTER COLUMN source_confirmed DROP DEFAULT;
"""


def upgrade() -> None:
    op.execute(sa.text(LEDGER))
    for table in FACTS:
        op.execute(sa.text(_fact(table)))
    cols = [
        r[0]
        for r in op.get_bind().execute(
            sa.text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'chunk_ledger' AND is_generated = 'NEVER' "
                "AND column_name NOT IN ('confirmed_by', 'confirmed_at')"
            )
        )
    ]
    roles = ", ".join(ROLES)
    op.execute(sa.text(f"REVOKE INSERT ON chunk_ledger FROM {roles}"))
    op.execute(sa.text(f"GRANT INSERT ({', '.join(cols)}) ON chunk_ledger TO {roles}"))


def downgrade() -> None:
    for table in FACTS:
        op.execute(
            sa.text(
                f"ALTER TABLE {table} DROP CONSTRAINT {table}_source_authority_fk, "
                f"DROP CONSTRAINT {table}_level2_live_needs_confirmed_chunk, "
                f"DROP COLUMN state, DROP COLUMN source_confirmed"
            )
        )
    op.execute(
        sa.text(
            "ALTER TABLE chunk_ledger DROP CONSTRAINT chunk_ledger_confirmation_key, "
            "DROP CONSTRAINT chunk_level2_live_needs_confirmation, "
            "DROP CONSTRAINT chunk_confirmation_pair, DROP COLUMN is_confirmed, "
            "DROP COLUMN confirmed_at, DROP COLUMN confirmed_by"
        )
    )
    op.execute(sa.text(f"REVOKE INSERT ON chunk_ledger FROM {', '.join(ROLES)}"))
    op.execute(sa.text(f"GRANT INSERT ON chunk_ledger TO {', '.join(ROLES)}"))
