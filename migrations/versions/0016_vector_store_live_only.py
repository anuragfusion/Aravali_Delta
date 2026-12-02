"""a vector row can exist only for a LIVE chunk, and a level-2 one only if confirmed

docs/02: a quarantined chunk "is not in vector_store". Nothing enforced it, so a writer that
forgot would make unconfirmed level-2 text (or a retired chunk) retrievable with no error.

Same device as 0015: vector_store carries `chunk_state` and `source_confirmed`, which a composite
foreign key forces to equal the ledger's `state` and `is_confirmed`. CHECKs then pin
`chunk_state = 'live'` and require confirmation for `carrier_to_agency`. Because the key includes
`state`, changing a chunk away from live (retire, quarantine) while a vector row exists FAILS
LOUDLY: the retire path must delete the vectors first (core/db/repositories/vectors.py).
The table is empty today; NOT NULL without a default makes this migration fail if it is not.
"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

UP = """
ALTER TABLE chunk_ledger
  ADD CONSTRAINT chunk_ledger_vector_key
  UNIQUE (chunk_id, tenant_id, authority_type, is_confirmed, state);
ALTER TABLE vector_store
  ADD COLUMN chunk_state TEXT NOT NULL,
  ADD COLUMN source_confirmed BOOLEAN NOT NULL,
  ADD CONSTRAINT vector_store_only_live CHECK (chunk_state = 'live'),
  ADD CONSTRAINT vector_store_level2_confirmed
    CHECK (authority_type <> 'carrier_to_agency' OR source_confirmed),
  ADD CONSTRAINT vector_store_chunk_state_fk
    FOREIGN KEY (chunk_id, tenant_id, authority_type, source_confirmed, chunk_state)
    REFERENCES chunk_ledger (chunk_id, tenant_id, authority_type, is_confirmed, state);
"""

DOWN = """
ALTER TABLE vector_store
  DROP CONSTRAINT vector_store_chunk_state_fk,
  DROP CONSTRAINT vector_store_level2_confirmed,
  DROP CONSTRAINT vector_store_only_live,
  DROP COLUMN source_confirmed, DROP COLUMN chunk_state;
ALTER TABLE chunk_ledger DROP CONSTRAINT chunk_ledger_vector_key;
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text(DOWN))
