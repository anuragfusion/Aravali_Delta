"""vector_store.scope_resolution, one SQL writer for a vector row, and a confirm that needs a vector

1. `is_expandable_scope BOOLEAN` becomes `scope_resolution`, because there are three cases and a
   boolean can hold two: 'expanded' (the array is filled), 'blocked_on_reference' (empty only
   because a reference value is NULL: it can run again the day one is verified, so this IS the work
   queue) and 'unknown' (empty and nothing a reference value can change). A CHECK ties 'expanded' to
   a non-empty array, so the column cannot disagree with the data it summarises. Nothing used the old
   column and the table is empty; NOT NULL without a default makes this fail if it is not.

2. `write_chunk_vector` builds a vector row FROM THE LEDGER ROW (scope, mode, authority, carrier,
   class codes, appetite), so the ingest path and the confirm path cannot write different metadata.
   It raises if the chunk is not found, never silently inserting nothing.

3. `review_confirm_chunk` now takes the embedding. A level-2 chunk becomes live only together with
   its vector, in one transaction: with no vector it returns 'no_vector' and changes nothing. There is
   no window in which a confirmed chunk is live and unsearchable (invariant: live means a vector).
"""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None

HEAD = "LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$"

COLUMN = """
ALTER TABLE vector_store
  DROP COLUMN is_expandable_scope,
  ADD COLUMN scope_resolution TEXT NOT NULL
    CHECK (scope_resolution IN ('expanded','blocked_on_reference','unknown')),
  ADD CONSTRAINT vector_scope_matches_array
    CHECK ((scope_resolution = 'expanded') = (cardinality(jurisdictions) > 0))
"""

WRITER = """
CREATE FUNCTION write_chunk_vector(p_chunk uuid, p_vec text, p_model text, p_version text,
                                   p_lex text, p_epoch bigint) RETURNS void
LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
DECLARE n int;
BEGIN
  INSERT INTO vector_store (chunk_id, embedding_version, embedding_model, embedding, tsv, tenant_id,
    jurisdictions, scope_resolution, jurisdiction_mode, carrier_id, lob_codes, class_codes, appetite,
    authority_type, authority_rank, corpus_epoch, content_kind, chunk_state, source_confirmed)
  SELECT c.chunk_id, p_version, p_model, p_vec::halfvec, to_tsvector('english', p_lex), c.tenant_id,
    c.jurisdictions, c.provenance->'scope_resolution'->>'value', c.jurisdiction_mode,
    (SELECT s.carrier_id FROM sources_registry s
       WHERE s.source_id = c.source_id AND s.tenant_id = c.tenant_id),
    '{}',
    ARRAY(SELECT jsonb_array_elements_text(c.provenance->'class_codes'->'value')),
    CASE WHEN c.provenance->'polarity'->>'value' IN ('target','acceptable','restricted','declined')
         THEN c.provenance->'polarity'->>'value' END,
    c.authority_type, c.authority_rank, p_epoch, NULL, c.state, c.is_confirmed
  FROM chunk_ledger c WHERE c.chunk_id = p_chunk;
  GET DIAGNOSTICS n = ROW_COUNT;
  IF n <> 1 THEN RAISE EXCEPTION 'write_chunk_vector: chunk % not found', p_chunk; END IF;
END $$;
"""

CONFIRM = f"""
CREATE FUNCTION review_confirm_chunk(p_chunk uuid, p_reviewer text, p_vec text, p_model text,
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

# The 0019 definition, kept so the downgrade restores exactly what existed.
OLD_CONFIRM = f"""
CREATE FUNCTION review_confirm_chunk(p_chunk uuid, p_reviewer text) RETURNS text {HEAD}
DECLARE t text := app_tenant(); c chunk_ledger%ROWTYPE; old uuid[];
BEGIN
  IF p_reviewer IS NULL OR btrim(p_reviewer) = '' THEN RETURN 'no_reviewer'; END IF;
  SELECT * INTO c FROM chunk_ledger WHERE chunk_id = p_chunk AND tenant_id = t FOR UPDATE;
  IF NOT FOUND THEN RETURN 'not_found'; END IF;
  IF c.state <> 'quarantined' OR c.quarantine_reason IS DISTINCT FROM 'awaiting_human_confirmation'
     OR c.authority_type <> 'carrier_to_agency' THEN RETURN 'wrong_state'; END IF;
  IF c.jurisdiction_mode IS NULL THEN RETURN 'no_mode'; END IF;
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
    ON CONFLICT (scope_key) DO UPDATE SET epoch = corpus_epochs.epoch + 1;
  RETURN 'ok';
END $$;
"""

GRANTS = """
REVOKE ALL ON FUNCTION write_chunk_vector(uuid, text, text, text, text, bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION write_chunk_vector(uuid, text, text, text, text, bigint)
  TO aravali_tenant, aravali_global, aravali_owner;
REVOKE ALL ON FUNCTION review_confirm_chunk(uuid, text, text, text, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION review_confirm_chunk(uuid, text, text, text, text, text) TO aravali_api
"""



def _split(sql: str) -> list[str]:
    return [p.strip() for p in sql.split(";\n") if p.strip()]


def upgrade() -> None:
    op.execute(sa.text(COLUMN))
    op.execute(sa.text("DROP FUNCTION review_confirm_chunk(uuid, text)"))
    op.execute(sa.text(WRITER))
    op.execute(sa.text(CONFIRM))
    for stmt in _split(GRANTS):
        op.execute(sa.text(stmt))


def downgrade() -> None:
    op.execute(sa.text("DROP FUNCTION review_confirm_chunk(uuid, text, text, text, text, text)"))
    op.execute(sa.text("DROP FUNCTION write_chunk_vector(uuid, text, text, text, text, bigint)"))
    op.execute(sa.text(OLD_CONFIRM))
    op.execute(
        sa.text(
            "GRANT EXECUTE ON FUNCTION review_confirm_chunk(uuid, text) TO aravali_api"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE vector_store DROP CONSTRAINT vector_scope_matches_array, "
            "DROP COLUMN scope_resolution, ADD COLUMN is_expandable_scope BOOLEAN NOT NULL"
        )
    )
