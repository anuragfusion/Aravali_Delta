"""document_legend_entries accepts a fourth kind, 'mark' (ADR 0058 option 1, owner 2026-12-17)

One concern: the `kind` CHECK listed 'legend', 'heading' and 'lob'. A `mark` entry is one measured mark
group of a document's table cells (same glyph and colour, or a drawn mark's colour and ink step); a person
confirms its LEVEL exactly as a legend entry (confirm_legend_entry already refuses only 'lob'). The
existing `code_only_on_lob` and `lob_has_no_level` checks keep a mark entry level-only. Nothing else
changes: no grant, no policy, no column. Downgrade refuses if any 'mark' row exists: confirmed entries
are evidence and are never deleted to make a downgrade pass.
"""

import sqlalchemy as sa
from alembic import op

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None

T = "document_legend_entries"


def _set(kinds: str) -> None:
    op.execute(sa.text(f"ALTER TABLE {T} DROP CONSTRAINT {T}_kind_check"))
    op.execute(sa.text(f"ALTER TABLE {T} ADD CONSTRAINT {T}_kind_check CHECK (kind IN ({kinds}))"))


def upgrade() -> None:
    _set("'legend','heading','lob','mark'")


def downgrade() -> None:
    _set("'legend','heading','lob'")
