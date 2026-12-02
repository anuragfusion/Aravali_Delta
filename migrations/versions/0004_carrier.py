"""carriers: group owns entity, entity owns program

Appetite attaches to carriers or carrier_programs, never to the group.
A carrier's US and Canadian companies are separate entities.
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE carrier_groups (
  group_id UUID PRIMARY KEY,
  name     TEXT NOT NULL
);
CREATE TABLE carriers (
  carrier_id          UUID PRIMARY KEY,
  group_id            UUID REFERENCES carrier_groups (group_id),
  name                TEXT NOT NULL,
  country             CHAR(2) NOT NULL CHECK (country IN ('US','CA')),
  naic_code           TEXT,
  am_best_rating      TEXT,  -- VERIFY: AM Best ratings may be licensed content (docs/verify.md)
  am_best_rating_asof DATE
);
CREATE TABLE carrier_programs (
  program_id UUID PRIMARY KEY,
  carrier_id UUID NOT NULL REFERENCES carriers (carrier_id),
  name       TEXT NOT NULL
);
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE carrier_programs, carriers, carrier_groups CASCADE"))
