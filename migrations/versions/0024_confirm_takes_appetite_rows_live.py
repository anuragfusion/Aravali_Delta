"""A confirmed level-2 chunk takes its own appetite rows live, in the same transaction (invariant 19)

Until now `review_confirm_chunk` made the chunk live and left its `appetite_rows` quarantined: the
answer path read a confirmed chunk and an empty grid, a silent gap (docs/verify.md).

  - `review_confirm_chunk` also sets `state = 'live', source_confirmed = true` on the rows whose
    `source_chunk_id` is that chunk, and records how many in the audit entry. Rows of any other chunk
    are not touched, and nothing is deleted.
  - the function runs as the owner, and `appetite_rows` has row security FORCED with no policy for the
    owner, so its UPDATE matched nothing and the confirm failed at commit. Two owner policies are
    added, the same shape migration 0019 gave `chunk_ledger`: read, and update of existing rows. The
    owner still cannot insert or delete a row.
  - `appetite_rows_source_authority_fk` ties a row's `source_confirmed` to its chunk's `is_confirmed`.
    Confirming flips the chunk's value first, which the immediate constraint refused while the rows
    still held the old one. It becomes DEFERRABLE INITIALLY DEFERRED, so both change in one
    transaction and the check still runs at commit: a row can never be confirmed against an
    unconfirmed chunk, or the reverse.
"""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

HEAD = "LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$"

FK = (
    "ALTER TABLE appetite_rows ADD CONSTRAINT appetite_rows_source_authority_fk "
    "FOREIGN KEY (source_chunk_id, tenant_id, authority_type, source_confirmed) "
    "REFERENCES chunk_ledger (chunk_id, tenant_id, authority_type, is_confirmed)"
)

CONFIRM = f"""
CREATE OR REPLACE FUNCTION review_confirm_chunk(p_chunk uuid, p_reviewer text, p_vec text, p_model text,
                                     p_version text, p_lex text) RETURNS text {HEAD}
DECLARE t text := app_tenant(); c chunk_ledger%ROWTYPE; old uuid[]; ep bigint; n_rows int;
BEGIN
  IF p_reviewer IS NULL OR btrim(p_reviewer) = '' THEN RETURN 'no_reviewer'; END IF;
  IF p_vec IS NULL OR p_model IS NULL OR p_version IS NULL OR p_lex IS NULL THEN
    RETURN 'no_vector';
  END IF;
  SELECT * INTO c FROM chunk_ledger WHERE chunk_id = p_chunk AND tenant_id = t FOR UPDATE;
  IF NOT FOUND THEN RETURN 'not_found'; END IF;
  IF c.state <> 'quarantined' OR c.quarantine_reason IS DISTINCT FROM 'awaiting_human_confirmation'
     OR c.authority_type <> 'carrier_to_agency' THEN RETURN 'wrong_state'; END IF;
  IF c.jurisdiction_mode IS NULL THEN RETURN 'no_mode'; END IF;
  IF c.provenance->'scope_resolution'->>'value' IS NULL THEN RETURN 'no_scope'; END IF;
  SELECT coalesce(array_agg(chunk_id), '{{}}') INTO old FROM chunk_ledger
    WHERE tenant_id = t AND source_id = c.source_id AND slot_key = c.slot_key
      AND state = 'live' AND chunk_id <> c.chunk_id;
  DELETE FROM vector_store WHERE chunk_id = ANY(old);
  UPDATE chunk_ledger SET state = 'retired', retired_at = now(), superseded_by = c.chunk_id
    WHERE chunk_id = ANY(old);
  UPDATE chunk_ledger SET state = 'live', quarantine_reason = NULL, is_stale = false,
    confirmed_by = p_reviewer, confirmed_at = now() WHERE chunk_id = c.chunk_id;
  UPDATE appetite_rows SET state = 'live', source_confirmed = true
    WHERE source_chunk_id = c.chunk_id AND tenant_id = t AND state = 'quarantined';
  GET DIAGNOSTICS n_rows = ROW_COUNT;
  INSERT INTO audit_log (audit_id, tenant_id, actor, action, store, detail, created_at)
    VALUES (gen_random_uuid(), t, p_reviewer, 'confirm_chunk', 'chunk_ledger',
            jsonb_build_object('chunk_id', p_chunk, 'retired', to_jsonb(old),
                               'appetite_rows', n_rows), now());
  INSERT INTO corpus_epochs (scope_key, tenant_id, epoch) VALUES (t, t, 1)
    ON CONFLICT (scope_key) DO UPDATE SET epoch = corpus_epochs.epoch + 1 RETURNING epoch INTO ep;
  PERFORM write_chunk_vector(p_chunk, p_vec, p_model, p_version, p_lex, ep);
  RETURN 'ok';
END $$;
"""

# The 0021 definition, kept so the downgrade restores exactly what existed.
OLD_CONFIRM = f"""
CREATE OR REPLACE FUNCTION review_confirm_chunk(p_chunk uuid, p_reviewer text, p_vec text, p_model text,
                                     p_version text, p_lex text) RETURNS text {HEAD}
DECLARE t text := app_tenant(); c chunk_ledger%ROWTYPE; old uuid[]; ep bigint;
BEGIN
  IF p_reviewer IS NULL OR btrim(p_reviewer) = '' THEN RETURN 'no_reviewer'; END IF;
  IF p_vec IS NULL OR p_model IS NULL OR p_version IS NULL OR p_lex IS NULL THEN
    RETURN 'no_vector';
  END IF;
  SELECT * INTO c FROM chunk_ledger WHERE chunk_id = p_chunk AND tenant_id = t FOR UPDATE;
  IF NOT FOUND THEN RETURN 'not_found'; END IF;
  IF c.state <> 'quarantined' OR c.quarantine_reason IS DISTINCT FROM 'awaiting_human_confirmation'
     OR c.authority_type <> 'carrier_to_agency' THEN RETURN 'wrong_state'; END IF;
  IF c.jurisdiction_mode IS NULL THEN RETURN 'no_mode'; END IF;
  IF c.provenance->'scope_resolution'->>'value' IS NULL THEN RETURN 'no_scope'; END IF;
  SELECT coalesce(array_agg(chunk_id), '{{}}') INTO old FROM chunk_ledger
    WHERE tenant_id = t AND source_id = c.source_id AND slot_key = c.slot_key
      AND state = 'live' AND chunk_id <> c.chunk_id;
  DELETE FROM vector_store WHERE chunk_id = ANY(old);
  UPDATE chunk_ledger SET state = 'retired', retired_at = now(), superseded_by = c.chunk_id
    WHERE chunk_id = ANY(old);
  UPDATE chunk_ledger SET state = 'live', quarantine_reason = NULL, is_stale = false,
    confirmed_by = p_reviewer, confirmed_at = now() WHERE chunk_id = c.chunk_id;
  INSERT INTO audit_log (audit_id, tenant_id, actor, action, store, detail, created_at)
    VALUES (gen_random_uuid(), t, p_reviewer, 'confirm_chunk', 'chunk_ledger',
            jsonb_build_object('chunk_id', p_chunk, 'retired', to_jsonb(old)), now());
  INSERT INTO corpus_epochs (scope_key, tenant_id, epoch) VALUES (t, t, 1)
    ON CONFLICT (scope_key) DO UPDATE SET epoch = corpus_epochs.epoch + 1 RETURNING epoch INTO ep;
  PERFORM write_chunk_vector(p_chunk, p_vec, p_model, p_version, p_lex, ep);
  RETURN 'ok';
END $$;
"""


POLICIES = [
    "CREATE POLICY review_owner_appetite_read ON appetite_rows FOR SELECT TO aravali_owner "
    "USING (true)",
    "CREATE POLICY review_owner_appetite_write ON appetite_rows FOR UPDATE TO aravali_owner "
    "USING (true) WITH CHECK (true)",
]


def upgrade() -> None:
    for stmt in POLICIES:
        op.execute(sa.text(stmt))
    op.execute(sa.text("ALTER TABLE appetite_rows DROP CONSTRAINT appetite_rows_source_authority_fk"))
    op.execute(sa.text(FK + " DEFERRABLE INITIALLY DEFERRED"))
    op.execute(sa.text(CONFIRM))


def downgrade() -> None:
    op.execute(sa.text("DROP POLICY review_owner_appetite_write ON appetite_rows"))
    op.execute(sa.text("DROP POLICY review_owner_appetite_read ON appetite_rows"))
    op.execute(sa.text(OLD_CONFIRM))
    op.execute(sa.text("ALTER TABLE appetite_rows DROP CONSTRAINT appetite_rows_source_authority_fk"))
    op.execute(sa.text(FK))
