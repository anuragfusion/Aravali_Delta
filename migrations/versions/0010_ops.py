"""ops: runs, attempts, traces, spend, keys, capture, feedback, audit, epochs

ingestion_runs: the CHECK ties queue to tenant in both directions, so a global-ingest run that
carries a tenant (or a tenant-ingest run with none) cannot even be stored.
audit_log has NO foreign key to tenants: offboarding receipts must outlive the tenant row.
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

TENANT = "tenant_id tenant_id_t NOT NULL REFERENCES tenants (tenant_id)"

RUNS = f"""
CREATE TABLE ingestion_runs (
  run_id     UUID PRIMARY KEY,
  {TENANT},
  queue      TEXT NOT NULL CHECK (queue IN ('tenant-ingest','global-ingest')),
  scope      TEXT GENERATED ALWAYS AS
               (CASE WHEN tenant_id = 'GLOBAL' THEN 'global' ELSE 'tenant' END) STORED,
  source_id  UUID,
  parser_version TEXT,
  normaliser_version TEXT,
  mode       TEXT NOT NULL DEFAULT 'normal' CHECK (mode IN ('normal','rebaseline')),
  outcome    TEXT NOT NULL CHECK (outcome IN ('pending','ok','noop','halted','error')),
  halt_reason TEXT,
  proposed_diff JSONB,
  trace_id   UUID NOT NULL,
  created_at TIMESTAMPTZ NOT NULL,
  finished_at TIMESTAMPTZ,
  UNIQUE (run_id, tenant_id),
  FOREIGN KEY (source_id, tenant_id) REFERENCES sources_registry (source_id, tenant_id),
  CHECK ((queue = 'global-ingest') = (tenant_id = 'GLOBAL'))
);
CREATE INDEX ingestion_runs_trace ON ingestion_runs (trace_id);
CREATE TABLE crawl_attempts (
  attempt_id  UUID PRIMARY KEY,
  {TENANT},
  source_id   UUID NOT NULL,
  status      TEXT NOT NULL,
  etag        TEXT,
  bytes       BIGINT,
  started_at  TIMESTAMPTZ NOT NULL,
  finished_at TIMESTAMPTZ,
  FOREIGN KEY (source_id, tenant_id) REFERENCES sources_registry (source_id, tenant_id)
);
"""

TRACES = f"""
CREATE TABLE query_traces (
  {TENANT},
  trace_id        UUID NOT NULL,
  question_hash   TEXT NOT NULL,
  route           TEXT,
  filters         JSONB,
  scopes_searched TEXT[] NOT NULL DEFAULT '{{}}',
  candidate_count INT,
  returned_count  INT,
  chunk_ids       UUID[] NOT NULL DEFAULT '{{}}',
  conflicts       JSONB,
  gaps            JSONB,
  cache_hit       BOOLEAN,
  cache_token     TEXT,
  timings         JSONB,
  outcome         TEXT NOT NULL CHECK (outcome IN ('ok','gap','halt','error')),
  created_at      TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (tenant_id, trace_id)
);
CREATE TABLE llm_spend (
  spend_id          UUID PRIMARY KEY,
  {TENANT},
  trace_id          UUID NOT NULL,
  task              TEXT NOT NULL CHECK (task IN ('embed','rerank','extract','classify')),
  model             TEXT NOT NULL,
  prompt_tokens     INT NOT NULL,
  completion_tokens INT NOT NULL,
  cost              NUMERIC(14,6) NOT NULL,  -- 6 places: per-call costs round to 0.00 at 2
  cost_currency     CHAR(3) NOT NULL,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX llm_spend_trace ON llm_spend (trace_id);
CREATE TABLE virtual_keys (
  key_id          UUID PRIMARY KEY,
  {TENANT},
  task            TEXT NOT NULL CHECK (task IN ('embed','rerank','extract','classify')),
  key_hash        TEXT NOT NULL,
  rpm_limit       INT NOT NULL,
  daily_budget    NUMERIC(14,2) NOT NULL,
  budget_currency CHAR(3) NOT NULL,
  status          TEXT NOT NULL CHECK (status IN ('active','revoked')),
  created_at      TIMESTAMPTZ NOT NULL,
  revoked_at      TIMESTAMPTZ
);
CREATE UNIQUE INDEX virtual_keys_active ON virtual_keys (tenant_id, task) WHERE status = 'active';
"""

CAPTURE = f"""
CREATE TABLE captured_interactions (
  interaction_id UUID PRIMARY KEY,
  {TENANT},
  trace_id       UUID NOT NULL,
  scope          TEXT NOT NULL CHECK (scope IN ('global_only','tenant')),
  payload        JSONB NOT NULL,
  corpus_epoch   BIGINT,
  gate_decisions JSONB NOT NULL DEFAULT '{{}}'::jsonb,
  created_at     TIMESTAMPTZ NOT NULL
);
CREATE TABLE feedback_events (
  event_id   UUID PRIMARY KEY,
  {TENANT},
  trace_id   UUID NOT NULL,
  chunk_ids  UUID[] NOT NULL DEFAULT '{{}}',
  signal     TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE audit_log (
  audit_id   UUID PRIMARY KEY,
  tenant_id  tenant_id_t NOT NULL,  -- deliberately no FK: receipts outlive the tenant row
  actor      TEXT NOT NULL,
  action     TEXT NOT NULL,
  store      TEXT,
  detail     JSONB NOT NULL DEFAULT '{{}}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL
);
-- Per scope, never one global counter. Scope keys: 'GLOBAL:{{carrier_id}}', 'GLOBAL:*', or a tenant id.
CREATE TABLE corpus_epochs (
  scope_key TEXT PRIMARY KEY,
  {TENANT},
  epoch     BIGINT NOT NULL DEFAULT 0,
  CHECK (scope_key = tenant_id OR (tenant_id = 'GLOBAL' AND scope_key LIKE 'GLOBAL:%'))
);
"""

DROP = (
    "corpus_epochs, audit_log, feedback_events, captured_interactions, virtual_keys, llm_spend, "
    "query_traces, crawl_attempts, ingestion_runs"
)


def upgrade() -> None:
    for sql in (RUNS, TRACES, CAPTURE):
        op.execute(sa.text(sql))


def downgrade() -> None:
    op.execute(sa.text(f"DROP TABLE {DROP} CASCADE"))
