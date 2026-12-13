"""the `structure` task (ADR 0056) can be billed and keyed: llm_spend and virtual_keys accept it

The task list is docs/10's; these two CHECKs mirror it. tenant_models is unchanged: no tenant chooses
the structure reader's model. Downgrade restores the four-task CHECKs (it fails while a `structure`
row exists, rather than deleting spend).
"""

import sqlalchemy as sa
from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None

TASKS = "'embed','rerank','extract','classify'"


def _checks(tasks: str) -> str:
    return "".join(
        f"ALTER TABLE {t} DROP CONSTRAINT {t}_task_check;"
        f"ALTER TABLE {t} ADD CONSTRAINT {t}_task_check CHECK (task IN ({tasks}));"
        for t in ("llm_spend", "virtual_keys")
    )


def upgrade() -> None:
    op.execute(sa.text(_checks(TASKS + ",'structure'")))


def downgrade() -> None:
    op.execute(sa.text(_checks(TASKS)))
