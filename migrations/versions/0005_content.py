"""content: sources_registry, documents, chunk_ledger, vector_store

chunk_ledger is the source of truth; vector_store is a rebuildable projection of it.
Every reference carries tenant_id in a composite FK, so a row in tenant A can never cite tenant B.
No HNSW index yet: whether per-tenant partial indexes are used at all is decided by the Phase A
benchmark spike (docs/12), not assumed.
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

AUTH = """
  authority_type TEXT NOT NULL CHECK (authority_type IN ('agency_sop','carrier_to_agency','carrier_published')),
  authority_rank SMALLINT NOT NULL,
  CHECK ((authority_type, authority_rank) IN
         (('agency_sop',100),('carrier_to_agency',50),('carrier_published',10)))"""

MODE = "('explicit_inclusion','explicit_exclusion','all_except','varies_unspecified','unknown')"
SHARE = (
    "('sop_carrier_preference','sop_class_restriction','sop_binding_rule',"
    "'sop_submission_workflow','sop_service_standard','sop_compliance_rule')"
)

SOURCES_DOCS = """
CREATE TABLE sources_registry (
  source_id            UUID PRIMARY KEY,
  tenant_id            tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  url                  TEXT,
  source_type          TEXT NOT NULL CHECK (source_type IN ('carrier_site','upload','email','other')),
  carrier_id           UUID REFERENCES carriers (carrier_id),
  auth_required        BOOLEAN NOT NULL DEFAULT false,
  crawl_frequency      INTERVAL,
  etag                 TEXT,
  last_modified        TEXT,
  last_crawled_at      TIMESTAMPTZ,
  last_changed_at      TIMESTAMPTZ,
  consecutive_failures INT NOT NULL DEFAULT 0,
  status               TEXT NOT NULL CHECK (status IN ('active','degraded','halted','disabled')),
  robots_allowed       BOOLEAN,
  UNIQUE (source_id, tenant_id)
);
CREATE TABLE documents (
  document_id   UUID PRIMARY KEY,
  tenant_id     tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  source_id     UUID NOT NULL,
  raw_hash      TEXT NOT NULL,
  content_hash  TEXT NOT NULL,
  revision      INT NOT NULL,
  superseded_by UUID,
  fetched_at    TIMESTAMPTZ NOT NULL,
  published_at  TIMESTAMPTZ,
  effective_date DATE,
  mime          TEXT,
  page_count    INT,
  storage_key   TEXT,
  UNIQUE (document_id, tenant_id),
  FOREIGN KEY (source_id, tenant_id) REFERENCES sources_registry (source_id, tenant_id),
  FOREIGN KEY (superseded_by, tenant_id) REFERENCES documents (document_id, tenant_id)
);
"""

LEDGER = f"""
CREATE TABLE chunk_ledger (
  chunk_id        UUID PRIMARY KEY,
  tenant_id       tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  lineage_id      UUID NOT NULL,
  source_id       UUID NOT NULL,
  first_document_id     UUID NOT NULL,
  last_seen_document_id UUID NOT NULL,
  chunk_hash      TEXT NOT NULL,
  stable_path     TEXT NOT NULL,
  display_path    TEXT NOT NULL,
  ordinal         INT NOT NULL,
  slot_key        TEXT NOT NULL,
  text            TEXT NOT NULL,
  token_count     INT NOT NULL,
  chunk_kind      TEXT NOT NULL CHECK (chunk_kind IN ('prose','table_row','table_block','list','sop_rule')),
  jurisdictions   TEXT[] NOT NULL DEFAULT '{{}}',
  jurisdiction_mode TEXT CHECK (jurisdiction_mode IN {MODE}),
  mode_inherited  BOOLEAN NOT NULL DEFAULT false,
  jurisdiction_expression TEXT,
  jurisdiction_exclusions TEXT[],
  {AUTH},
  provenance      JSONB NOT NULL DEFAULT '{{}}'::jsonb,
  page_start      INT,
  effective_date  DATE,
  effective_date_is_inferred BOOLEAN NOT NULL DEFAULT false,
  conditionality  BOOLEAN,
  document_kind   TEXT CHECK (document_kind IN ('appetite','guideline','rate','marketing')),
  state           TEXT NOT NULL CHECK (state IN ('live','quarantined','retired')),
  quarantine_reason TEXT,
  is_stale        BOOLEAN NOT NULL DEFAULT false,
  pending_retire_count INT NOT NULL DEFAULT 0,
  first_absent_at TIMESTAMPTZ,
  absent_parser_version TEXT,
  absent_normaliser_version TEXT,
  parser_version  TEXT NOT NULL,
  normaliser_version TEXT NOT NULL,
  revision        INT NOT NULL DEFAULT 1,
  superseded_by   UUID,
  first_seen_at   TIMESTAMPTZ NOT NULL,
  last_seen_at    TIMESTAMPTZ NOT NULL,
  retired_at      TIMESTAMPTZ,
  content_kind    TEXT CHECK (content_kind IN {SHARE}),
  UNIQUE (chunk_id, tenant_id),
  FOREIGN KEY (source_id, tenant_id) REFERENCES sources_registry (source_id, tenant_id),
  FOREIGN KEY (first_document_id, tenant_id) REFERENCES documents (document_id, tenant_id),
  FOREIGN KEY (last_seen_document_id, tenant_id) REFERENCES documents (document_id, tenant_id),
  FOREIGN KEY (superseded_by, tenant_id) REFERENCES chunk_ledger (chunk_id, tenant_id),
  -- invariant 2, enforced by the database: unknown never carries a populated array
  CHECK (jurisdiction_mode IS NULL OR jurisdiction_mode NOT IN ('varies_unspecified','unknown')
         OR cardinality(jurisdictions) = 0),
  -- a live chunk has a determined mode; a chunk whose enrichment failed is quarantined (inv. 6)
  CHECK (state <> 'live' OR jurisdiction_mode IS NOT NULL),
  CHECK ((state = 'retired') = (retired_at IS NOT NULL)),
  CHECK (state <> 'quarantined' OR quarantine_reason IS NOT NULL),
  -- only GLOBAL carries carrier_published; a tenant row can never forge it (inv. 1 and 10)
  CHECK (state <> 'live' OR ((tenant_id = 'GLOBAL') = (authority_type = 'carrier_published')))
);
-- unique on the replacement slot while live; NOT on (document_id, chunk_hash)
CREATE UNIQUE INDEX chunk_ledger_live_slot ON chunk_ledger (source_id, slot_key) WHERE state = 'live';
CREATE INDEX chunk_ledger_lineage ON chunk_ledger (lineage_id);
"""

VECTORS = f"""
CREATE TABLE vector_store (
  chunk_id          UUID NOT NULL,
  embedding_version TEXT NOT NULL,
  embedding_model   TEXT NOT NULL,
  embedding         halfvec NOT NULL,  -- dimension is per embedding_version, not fixed
  tsv               tsvector,
  tenant_id         tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  jurisdictions     TEXT[] NOT NULL DEFAULT '{{}}',
  is_expandable_scope BOOLEAN NOT NULL,  -- no default: a writer must decide (invariant 17)
  jurisdiction_mode TEXT NOT NULL CHECK (jurisdiction_mode IN {MODE}),
  carrier_id        UUID REFERENCES carriers (carrier_id),
  lob_codes         TEXT[] NOT NULL DEFAULT '{{}}',
  class_codes       TEXT[] NOT NULL DEFAULT '{{}}',
  appetite          TEXT CHECK (appetite IN ('target','acceptable','restricted','declined','unknown')),
  {AUTH},
  corpus_epoch      BIGINT NOT NULL,
  content_kind      TEXT CHECK (content_kind IN {SHARE}),
  PRIMARY KEY (chunk_id, embedding_version),
  FOREIGN KEY (chunk_id, tenant_id) REFERENCES chunk_ledger (chunk_id, tenant_id),
  CHECK (jurisdiction_mode NOT IN ('varies_unspecified','unknown') OR cardinality(jurisdictions) = 0),
  CHECK ((tenant_id = 'GLOBAL') = (authority_type = 'carrier_published'))
);
CREATE INDEX vector_store_tsv ON vector_store USING gin (tsv);
CREATE INDEX vector_store_jurisdictions ON vector_store USING gin (jurisdictions);
CREATE INDEX vector_store_tenant ON vector_store (tenant_id, carrier_id);
"""


def upgrade() -> None:
    for sql in (SOURCES_DOCS, LEDGER, VECTORS):
        op.execute(sa.text(sql))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE vector_store, chunk_ledger, documents, sources_registry CASCADE"))
