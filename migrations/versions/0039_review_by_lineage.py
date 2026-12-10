"""confirm, reject and the review queue tie a replacement to its predecessor by lineage, not by slot

A slot is a position; a lineage is an identity (ADR 0049). Since an unchanged chunk can now MOVE onto
the slot a quarantined replacement was written for (and the real predecessor is parked off it),
`review_confirm_chunk` retired whoever sat at the slot and deleted its vector: a sound fact gone with no
error. It now retires the live chunks of the replacement's own lineage.

  - `review_confirm_chunk`: predecessor = live chunks of `lineage_id`. A replacement (revision > 1) with
    no live predecessor retires nothing, and writes a second audit entry
    `confirm_chunk_predecessor_missing` so the anomaly is countable. A first version (revision 1) has no
    predecessor and no anomaly. The confirm entry gains `predecessor_missing`.
  - A slot held by a live chunk of ANOTHER lineage is a refusal, `slot_taken`: the replacement cannot
    go live on it, and nothing is written (a loud, defined stop instead of a unique violation).
  - `review_reject_chunk`: clears the staleness of the replacement's own predecessor, by lineage.

Function bodies are the 0024 and 0019 ones with only the matching changed. Grants are kept by
CREATE OR REPLACE. Downgrade restores the previous bodies.
"""

import sqlalchemy as sa
from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

HEAD = "LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$"

CONFIRM = f"""
CREATE OR REPLACE FUNCTION review_confirm_chunk(p_chunk uuid, p_reviewer text, p_vec text, p_model text,
                                     p_version text, p_lex text) RETURNS text {HEAD}
DECLARE t text := app_tenant(); c chunk_ledger%ROWTYPE; old uuid[]; ep bigint; n_rows int; missing boolean;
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
    WHERE tenant_id = t AND source_id = c.source_id AND lineage_id = c.lineage_id
      AND state = 'live' AND chunk_id <> c.chunk_id;
  missing := c.revision > 1 AND cardinality(old) = 0;
  IF EXISTS (SELECT 1 FROM chunk_ledger WHERE tenant_id = t AND source_id = c.source_id
             AND slot_key = c.slot_key AND state = 'live' AND lineage_id <> c.lineage_id) THEN
    RETURN 'slot_taken';  -- an unrelated chunk holds the slot: nothing is written, nothing is retired
  END IF;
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
                               'appetite_rows', n_rows, 'predecessor_missing', missing), now());
  IF missing THEN
    INSERT INTO audit_log (audit_id, tenant_id, actor, action, store, detail, created_at)
      VALUES (gen_random_uuid(), t, p_reviewer, 'confirm_chunk_predecessor_missing', 'chunk_ledger',
              jsonb_build_object('chunk_id', p_chunk, 'lineage_id', c.lineage_id,
                                 'revision', c.revision), now());
  END IF;
  INSERT INTO corpus_epochs (scope_key, tenant_id, epoch) VALUES (t, t, 1)
    ON CONFLICT (scope_key) DO UPDATE SET epoch = corpus_epochs.epoch + 1 RETURNING epoch INTO ep;
  PERFORM write_chunk_vector(p_chunk, p_vec, p_model, p_version, p_lex, ep);
  RETURN 'ok';
END $$;
"""

REJECT = f"""
CREATE OR REPLACE FUNCTION review_reject_chunk(p_chunk uuid, p_reviewer text) RETURNS text {HEAD}
DECLARE t text := app_tenant(); c chunk_ledger%ROWTYPE;
BEGIN
  IF p_reviewer IS NULL OR btrim(p_reviewer) = '' THEN RETURN 'no_reviewer'; END IF;
  SELECT * INTO c FROM chunk_ledger WHERE chunk_id = p_chunk AND tenant_id = t FOR UPDATE;
  IF NOT FOUND THEN RETURN 'not_found'; END IF;
  IF c.state <> 'quarantined' OR c.quarantine_reason IS DISTINCT FROM 'awaiting_human_confirmation'
     OR c.authority_type <> 'carrier_to_agency' THEN RETURN 'wrong_state'; END IF;
  UPDATE chunk_ledger SET state = 'retired', retired_at = now() WHERE chunk_id = c.chunk_id;
  -- the predecessor was only stale because of this replacement; clear it unless another is waiting
  UPDATE chunk_ledger SET is_stale = false
    WHERE tenant_id = t AND source_id = c.source_id AND lineage_id = c.lineage_id AND state = 'live'
      AND NOT EXISTS (SELECT 1 FROM chunk_ledger q WHERE q.tenant_id = t
        AND q.source_id = c.source_id AND q.lineage_id = c.lineage_id AND q.state = 'quarantined');
  INSERT INTO audit_log (audit_id, tenant_id, actor, action, store, detail, created_at)
    VALUES (gen_random_uuid(), t, p_reviewer, 'reject_chunk', 'chunk_ledger',
            jsonb_build_object('chunk_id', p_chunk), now());
  RETURN 'ok';
END $$;
"""

OLD_CONFIRM = f"""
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

OLD_REJECT = f"""
CREATE OR REPLACE FUNCTION review_reject_chunk(p_chunk uuid, p_reviewer text) RETURNS text {HEAD}
DECLARE t text := app_tenant(); c chunk_ledger%ROWTYPE;
BEGIN
  IF p_reviewer IS NULL OR btrim(p_reviewer) = '' THEN RETURN 'no_reviewer'; END IF;
  SELECT * INTO c FROM chunk_ledger WHERE chunk_id = p_chunk AND tenant_id = t FOR UPDATE;
  IF NOT FOUND THEN RETURN 'not_found'; END IF;
  IF c.state <> 'quarantined' OR c.quarantine_reason IS DISTINCT FROM 'awaiting_human_confirmation'
     OR c.authority_type <> 'carrier_to_agency' THEN RETURN 'wrong_state'; END IF;
  UPDATE chunk_ledger SET state = 'retired', retired_at = now() WHERE chunk_id = c.chunk_id;
  -- the predecessor was only stale because of this replacement; clear it unless another is waiting
  UPDATE chunk_ledger SET is_stale = false
    WHERE tenant_id = t AND source_id = c.source_id AND slot_key = c.slot_key AND state = 'live'
      AND NOT EXISTS (SELECT 1 FROM chunk_ledger q WHERE q.tenant_id = t
        AND q.source_id = c.source_id AND q.slot_key = c.slot_key AND q.state = 'quarantined');
  INSERT INTO audit_log (audit_id, tenant_id, actor, action, store, detail, created_at)
    VALUES (gen_random_uuid(), t, p_reviewer, 'reject_chunk', 'chunk_ledger',
            jsonb_build_object('chunk_id', p_chunk), now());
  RETURN 'ok';
END $$;
"""


def upgrade() -> None:
    op.execute(sa.text(CONFIRM))
    op.execute(sa.text(REJECT))


def downgrade() -> None:
    op.execute(sa.text(OLD_CONFIRM))
    op.execute(sa.text(OLD_REJECT))
