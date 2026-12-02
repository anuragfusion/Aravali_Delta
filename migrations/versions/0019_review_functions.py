"""the reviewer path: the only way a level-2 chunk goes live or an ontology edge is curated

Four SECURITY DEFINER functions, each one narrow transition (ADR 0014):
  review_confirm_chunk / review_reject_chunk  called by the request role, for the CALLER's tenant
  review_curate_edge   / review_reject_edge   called by the service role only (GLOBAL ontology)

They return a status text ('ok', 'not_found', 'wrong_state', 'no_mode', 'no_reviewer') so the
caller can answer precisely without parsing errors. Each success writes an audit_log row; a change
to what is served bumps the scope's corpus epoch. The tenant check is `app_tenant()`, which fails
closed with no context, so a function called without one raises.

The owner role runs them (SECURITY DEFINER), so it needs row policies on the tables they touch.
The owner is the migration role and already owns these tables; the application never uses it.
"""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

OWNER_POLICIES = """
CREATE POLICY review_owner_chunks_read ON chunk_ledger FOR SELECT TO aravali_owner USING (true);
CREATE POLICY review_owner_chunks_write ON chunk_ledger FOR UPDATE TO aravali_owner
  USING (true) WITH CHECK (true);
CREATE POLICY review_owner_vectors ON vector_store FOR ALL TO aravali_owner
  USING (true) WITH CHECK (true);
CREATE POLICY review_owner_audit ON audit_log FOR INSERT TO aravali_owner WITH CHECK (true);
CREATE POLICY review_owner_epochs ON corpus_epochs FOR ALL TO aravali_owner
  USING (true) WITH CHECK (true);
"""

HEAD = "LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$"

CONFIRM = f"""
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

REJECT = f"""
CREATE FUNCTION review_reject_chunk(p_chunk uuid, p_reviewer text) RETURNS text {HEAD}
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


def _edge(name: str, status: str, bump: bool) -> str:
    epoch = (
        "INSERT INTO corpus_epochs (scope_key, tenant_id, epoch) VALUES ('GLOBAL:*', 'GLOBAL', 1) "
        "ON CONFLICT (scope_key) DO UPDATE SET epoch = corpus_epochs.epoch + 1;"
        if bump
        else ""
    )
    return f"""
CREATE FUNCTION review_{name}_edge(p_edge uuid, p_reviewer text) RETURNS text {HEAD}
DECLARE s text;
BEGIN
  IF p_reviewer IS NULL OR btrim(p_reviewer) = '' THEN RETURN 'no_reviewer'; END IF;
  SELECT status INTO s FROM concept_edges WHERE edge_id = p_edge FOR UPDATE;
  IF NOT FOUND THEN RETURN 'not_found'; END IF;
  IF s <> 'proposed' THEN RETURN 'wrong_state'; END IF;
  UPDATE concept_edges SET status = '{status}', reviewed_by = p_reviewer, reviewed_at = now()
    WHERE edge_id = p_edge;
  INSERT INTO audit_log (audit_id, tenant_id, actor, action, store, detail, created_at)
    VALUES (gen_random_uuid(), 'GLOBAL', p_reviewer, '{name}_edge', 'concept_edges',
            jsonb_build_object('edge_id', p_edge), now());
  {epoch}
  RETURN 'ok';
END $$;
"""


GRANTS = """
REVOKE ALL ON FUNCTION review_confirm_chunk(uuid, text), review_reject_chunk(uuid, text),
  review_curate_edge(uuid, text), review_reject_edge(uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION review_confirm_chunk(uuid, text), review_reject_chunk(uuid, text)
  TO aravali_api;
GRANT EXECUTE ON FUNCTION review_curate_edge(uuid, text), review_reject_edge(uuid, text)
  TO aravali_service;
"""

DROP = """
DROP FUNCTION review_confirm_chunk(uuid, text), review_reject_chunk(uuid, text),
  review_curate_edge(uuid, text), review_reject_edge(uuid, text);
DROP POLICY review_owner_chunks_read ON chunk_ledger;
DROP POLICY review_owner_chunks_write ON chunk_ledger;
DROP POLICY review_owner_vectors ON vector_store;
DROP POLICY review_owner_audit ON audit_log;
DROP POLICY review_owner_epochs ON corpus_epochs;
"""


def _split(sql: str) -> list[str]:
    return [p.strip() for p in sql.split(";\n") if p.strip()]


def upgrade() -> None:
    for stmt in _split(OWNER_POLICIES):
        op.execute(sa.text(stmt))
    for body in (CONFIRM, REJECT, _edge("curate", "curated", True), _edge("reject", "rejected", False)):
        op.execute(sa.text(body))
    for stmt in _split(GRANTS):
        op.execute(sa.text(stmt))


def downgrade() -> None:
    for stmt in _split(DROP):
        op.execute(sa.text(stmt))
