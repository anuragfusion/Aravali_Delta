"""vector_store.jurisdiction_exclusions (ADR 0055): the states a chunk's own text names as exceptions

Copied from the ledger by write_chunk_vector, like every other filter column, so retrieval can return a
chunk that excepts an asked state with that state's matches (labelled `excluded`) and keep it out of the
"no states" list. Existing rows are backfilled from the ledger. Table-level grants cover the new column;
the function keeps its EXECUTE grants (CREATE OR REPLACE).
"""

from alembic import op

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None

_INSERT = """
  INSERT INTO vector_store (chunk_id, embedding_version, embedding_model, embedding, tsv, tenant_id,
    jurisdictions, scope_resolution, jurisdiction_mode, carrier_id, lob_codes, class_codes, appetite,
    authority_type, authority_rank, corpus_epoch, content_kind, chunk_state, source_confirmed{extra_col})
  SELECT c.chunk_id, p_version, p_model, p_vec::halfvec, to_tsvector('english', p_lex), c.tenant_id,
    c.jurisdictions, c.provenance->'scope_resolution'->>'value', c.jurisdiction_mode,
    (SELECT s.carrier_id FROM sources_registry s
       WHERE s.source_id = c.source_id AND s.tenant_id = c.tenant_id),
    '{{}}',
    ARRAY(SELECT jsonb_array_elements_text(c.provenance->'class_codes'->'value')),
    CASE WHEN c.provenance->'polarity'->>'value' IN ('target','acceptable','restricted','declined')
         THEN c.provenance->'polarity'->>'value' END,
    c.authority_type, c.authority_rank, p_epoch, NULL, c.state, c.is_confirmed{extra_val}
  FROM chunk_ledger c WHERE c.chunk_id = p_chunk;"""

_FUNCTION = """
CREATE OR REPLACE FUNCTION write_chunk_vector(p_chunk uuid, p_vec text, p_model text, p_version text,
  p_lex text, p_epoch bigint) RETURNS void
LANGUAGE plpgsql SET search_path = public, pg_temp
AS $$
DECLARE n int;
BEGIN
{insert}
  GET DIAGNOSTICS n = ROW_COUNT;
  IF n <> 1 THEN RAISE EXCEPTION 'write_chunk_vector: chunk % not found', p_chunk; END IF;
END $$
"""

NEW = _FUNCTION.format(
    insert=_INSERT.format(
        extra_col=",\n    jurisdiction_exclusions",
        extra_val=",\n    coalesce(c.jurisdiction_exclusions, '{}')",
    )
)
OLD = _FUNCTION.format(insert=_INSERT.format(extra_col="", extra_val=""))


def upgrade() -> None:
    op.execute("ALTER TABLE vector_store ADD COLUMN jurisdiction_exclusions TEXT[] NOT NULL DEFAULT '{}'")
    op.execute(
        "UPDATE vector_store v SET jurisdiction_exclusions = c.jurisdiction_exclusions "
        "FROM chunk_ledger c WHERE c.chunk_id = v.chunk_id "
        "AND cardinality(coalesce(c.jurisdiction_exclusions, '{}')) > 0"
    )
    op.execute(NEW)


def downgrade() -> None:
    op.execute(OLD)
    op.execute("ALTER TABLE vector_store DROP COLUMN jurisdiction_exclusions")
