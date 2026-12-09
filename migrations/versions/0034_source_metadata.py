"""what a GLOBAL source is, from ops/global_sources_v2.csv; and the `blocked` and `parked` statuses

One concern: source metadata written by the loader (ops/load_sources.py, service role).
- `market`: normalised, display only ('admitted', 'surplus_lines'). # VERIFY: placement must not read
  it until surplus-lines rules in `jurisdiction_line_rules` are verified (docs/verify.md).
- `market_raw`: the CSV's value as written; '(platform)' and '(MGA)' are channels and stay here.
- `program`, `division`: the CSV's segment, and the owner's division ruling (Intact Ocean Marine,
  Nationwide E-Risk).
- `lob_hint`, `jurisdictions_hint`, `source_note`: notes for a person. NO code path reads them for
  scope; a document's scope comes from the document. Empty is NULL, never an empty array.
- `expected_format`: what the CSV says the URL serves. An `html` source is registered and skipped by
  the fetcher (`unsupported_format`, counted in the ops view) until HTML can be parsed.
- status `blocked`: 403/451, the crawler's location or a WAF, not the source's fault. (This text first
  said 36 links were geo-blocked from India; the fetch of 2026-12-09 found none: 0 of 132 blocked,
  corrected here, docs/verify.md.) `parked`: registered, never fetched (Pathpoint, a marketplace).
"""

import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None

OLD = "'active','degraded','halted','disabled'"
NEW = "'active','degraded','halted','disabled','blocked','parked'"


def upgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE sources_registry "
            "ADD COLUMN market TEXT[] CHECK (market <@ ARRAY['admitted','surplus_lines']::text[] "
            "AND cardinality(market) > 0), "
            "ADD COLUMN market_raw TEXT, "
            "ADD COLUMN program TEXT, "
            "ADD COLUMN division TEXT, "
            "ADD COLUMN lob_hint TEXT, "
            "ADD COLUMN jurisdictions_hint TEXT[] CHECK (cardinality(jurisdictions_hint) > 0), "
            "ADD COLUMN source_note TEXT, "
            "ADD COLUMN expected_format TEXT CHECK (expected_format IN ('pdf','html')), "
            "ADD CONSTRAINT sources_market_has_raw CHECK (market IS NULL OR market_raw IS NOT NULL)"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE sources_registry DROP CONSTRAINT sources_registry_status_check, "
            f"ADD CONSTRAINT sources_registry_status_check CHECK (status IN ({NEW}))"
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE sources_registry DROP CONSTRAINT sources_registry_status_check, "
            f"ADD CONSTRAINT sources_registry_status_check CHECK (status IN ({OLD}))"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE sources_registry DROP CONSTRAINT sources_market_has_raw, "
            "DROP COLUMN expected_format, DROP COLUMN source_note, DROP COLUMN jurisdictions_hint, DROP COLUMN lob_hint, "
            "DROP COLUMN division, DROP COLUMN program, DROP COLUMN market_raw, DROP COLUMN market"
        )
    )
