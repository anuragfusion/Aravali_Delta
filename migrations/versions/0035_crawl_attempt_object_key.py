"""a crawl attempt names the object it stored

One concern: the fetcher can now store bytes without ingesting them (`--no-ingest`), so the attempt and
the stored object must stay joined: `object_key` is the `corpus/{source_id}/{sha256}.pdf` key the bytes
were put under, NULL for an attempt that stored nothing (a 403, a timeout, an html source) and for every
attempt written before this. A later ingest starts from the key and never fetches again.
"""

import sqlalchemy as sa
from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE crawl_attempts ADD COLUMN object_key TEXT"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE crawl_attempts DROP COLUMN object_key"))
