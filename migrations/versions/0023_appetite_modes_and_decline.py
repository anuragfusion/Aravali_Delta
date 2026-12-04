"""appetite_rows takes all five jurisdiction modes and a sixth level; documents record can_express_decline
(ADR 0028 decisions 1, 2 and 5)

D2 is one schema change, so this is one migration although it touches three concerns on purpose:

  - `appetite` gains `not_applicable`: the carrier said the line does not apply to the class. It is
    not a gap (`unknown`) and not a refusal (`declined`).
  - `appetite_rows` takes `explicit_exclusion` and `all_except` (migration 0022 allowed three, so
    "all states except HI" could live on a chunk but not as a row). `scope_resolution` says whether a
    row's states were filled in, and `jurisdiction_exclusions` keeps what was excluded so a later
    verified reference value can re-expand it. One CHECK ties mode, resolution and state together:

        mode                                 resolution             jurisdiction_code
        explicit_inclusion                   expanded               a state
        all_except / explicit_exclusion      expanded               a state (one row per state left)
        all_except / explicit_exclusion      blocked_on_reference   NULL (exclusions kept)
        varies_unspecified / unknown         unknown                NULL, never filled in (invariant 2)

  - `documents.can_express_decline` is NULL, TRUE or FALSE, and NULL means "not computed", never
    "cannot decline" (invariant 17).

Existing rows keep their meaning: an explicit row is `expanded`, any other is `unknown`. The downgrade
refuses to run while a row uses anything the old table cannot hold, because nothing is ever deleted
here (invariants 4, 5).
"""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

EXCLUDING = "('all_except','explicit_exclusion')"

UP = [
    "ALTER TABLE appetite_rows DROP CONSTRAINT appetite_rows_appetite_check",
    "ALTER TABLE appetite_rows ADD CONSTRAINT appetite_rows_appetite_check CHECK (appetite IN "
    "('target','acceptable','restricted','declined','not_applicable','unknown'))",
    "ALTER TABLE appetite_rows DROP CONSTRAINT appetite_rows_scope_matches_mode",
    "ALTER TABLE appetite_rows DROP CONSTRAINT appetite_rows_mode_values",
    "ALTER TABLE appetite_rows ADD CONSTRAINT appetite_rows_mode_values CHECK (jurisdiction_mode IN "
    "('explicit_inclusion','explicit_exclusion','all_except','varies_unspecified','unknown'))",
    "ALTER TABLE appetite_rows ADD COLUMN scope_resolution TEXT",
    "ALTER TABLE appetite_rows ADD COLUMN jurisdiction_exclusions TEXT[]",
    "UPDATE appetite_rows SET scope_resolution = CASE WHEN jurisdiction_mode = 'explicit_inclusion' "
    "THEN 'expanded' ELSE 'unknown' END",
    "ALTER TABLE appetite_rows ALTER COLUMN scope_resolution SET NOT NULL",
    "ALTER TABLE appetite_rows ADD CONSTRAINT appetite_rows_resolution_values CHECK "
    "(scope_resolution IN ('expanded','blocked_on_reference','unknown'))",
    f"""ALTER TABLE appetite_rows ADD CONSTRAINT appetite_rows_scope_matches_mode CHECK (
  (jurisdiction_mode = 'explicit_inclusion' AND scope_resolution = 'expanded'
     AND jurisdiction_code IS NOT NULL)
  OR (jurisdiction_mode IN {EXCLUDING} AND scope_resolution = 'expanded'
     AND jurisdiction_code IS NOT NULL)
  OR (jurisdiction_mode IN {EXCLUDING} AND scope_resolution = 'blocked_on_reference'
     AND jurisdiction_code IS NULL)
  OR (jurisdiction_mode IN ('varies_unspecified','unknown') AND scope_resolution = 'unknown'
     AND jurisdiction_code IS NULL))""",
    f"""ALTER TABLE appetite_rows ADD CONSTRAINT appetite_rows_exclusions_named CHECK (
  jurisdiction_mode NOT IN {EXCLUDING} OR COALESCE(cardinality(jurisdiction_exclusions), 0) > 0)""",
    "ALTER TABLE documents ADD COLUMN can_express_decline BOOLEAN",
]

# Refuses, never deletes, while any row needs what the old table cannot hold.
GUARD = """
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM appetite_rows WHERE appetite = 'not_applicable'
             OR jurisdiction_mode IN ('explicit_exclusion','all_except')) THEN
    RAISE EXCEPTION 'appetite_rows holds not_applicable or exclusion rows: cannot downgrade';
  END IF;
END $$"""

DOWN = [
    "ALTER TABLE documents DROP COLUMN can_express_decline",
    "ALTER TABLE appetite_rows DROP CONSTRAINT appetite_rows_exclusions_named",
    "ALTER TABLE appetite_rows DROP CONSTRAINT appetite_rows_scope_matches_mode",
    "ALTER TABLE appetite_rows DROP CONSTRAINT appetite_rows_resolution_values",
    "ALTER TABLE appetite_rows DROP COLUMN jurisdiction_exclusions",
    "ALTER TABLE appetite_rows DROP COLUMN scope_resolution",
    "ALTER TABLE appetite_rows DROP CONSTRAINT appetite_rows_mode_values",
    "ALTER TABLE appetite_rows ADD CONSTRAINT appetite_rows_mode_values CHECK "
    "(jurisdiction_mode IN ('explicit_inclusion','varies_unspecified','unknown'))",
    """ALTER TABLE appetite_rows ADD CONSTRAINT appetite_rows_scope_matches_mode CHECK (
  (jurisdiction_mode = 'explicit_inclusion' AND jurisdiction_code IS NOT NULL)
  OR (jurisdiction_mode IN ('varies_unspecified','unknown') AND jurisdiction_code IS NULL))""",
    "ALTER TABLE appetite_rows DROP CONSTRAINT appetite_rows_appetite_check",
    "ALTER TABLE appetite_rows ADD CONSTRAINT appetite_rows_appetite_check CHECK (appetite IN "
    "('target','acceptable','restricted','declined','unknown'))",
]


def upgrade() -> None:
    for stmt in UP:
        op.execute(sa.text(stmt))


def downgrade() -> None:
    op.execute(sa.text(GUARD))
    for stmt in DOWN:
        op.execute(sa.text(stmt))
