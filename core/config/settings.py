"""Pydantic Settings: the only place a literal threshold, limit or model alias lives.

Provider and model ids are NOT here either: they live in ops/litellm/config.yaml. Settings
holds LiteLLM *aliases* per task, so code never names a model.
"""

from decimal import Decimal
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from pydantic import BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.config.catalog import DEFAULT_PATH as DEFAULT_CATALOG_PATH
from core.config.tasks import Task


class DbRole(StrEnum):
    """Postgres login roles. Grants and RLS policies live in migrations 0011 and 0012."""

    OWNER = "owner"  # migrations only
    API = "api"  # request path: reads GLOBAL + own tenant
    TENANT = "tenant"  # tenant-ingest worker: no GLOBAL write
    GLOBAL = "global"  # global-ingest worker: GLOBAL only
    SERVICE = "service"  # ops rows and offboarding


class TaskConfig(BaseModel, frozen=True):
    alias: str
    fallbacks: tuple[str, ...] = ()


def _default_task_models() -> dict[Task, TaskConfig]:
    return {
        Task.EMBED: TaskConfig(alias="embed"),  # NO fallback, by rule (ADR 0003)
        Task.RERANK: TaskConfig(alias="rerank"),
        Task.EXTRACT: TaskConfig(alias="extract", fallbacks=("extract-fallback",)),
        Task.CLASSIFY: TaskConfig(alias="classify", fallbacks=("classify-fallback",)),
        Task.STRUCTURE: TaskConfig(
            alias="structure"
        ),  # NO fallback: one reader, one model (ADR 0056)
    }


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", frozen=True, extra="ignore", case_sensitive=False
    )

    env: str = "dev"

    pg_host: str = "localhost"
    pg_port: int = 5434
    pg_db: str = "aravali"
    pg_owner_password: SecretStr
    pg_api_password: SecretStr
    pg_tenant_password: SecretStr
    pg_global_password: SecretStr
    pg_service_password: SecretStr
    pg_superuser_password: SecretStr | None = None  # container init and the test harness only

    redis_queue_url: str
    redis_cache_url: str

    litellm_url: str
    litellm_master_key: SecretStr
    llm_timeout_seconds: float = 60.0
    llm_attempts: int = 3  # tries per gateway call; the provider drops a connection now and then
    llm_retry_backoff_seconds: float = 2.0  # waits 2 s, then 4 s
    key_rpm_limit: int = 60
    key_daily_budget_usd: Decimal = Decimal("5.00")

    max_tenant_models: int = 10  # saved models per tenant (docs/decisions/0011)
    model_catalog_path: Path = DEFAULT_CATALOG_PATH

    # Token verification (ADR 0031). FBSPL's own auth service issues tokens; Aravali only verifies them
    # with the issuer's PUBLIC keys and holds no signing key. Unset issuer or jwks_url: the API refuses
    # every authenticated request.
    jwt_issuer: str | None = None
    jwt_audience: str = "aravali"
    jwks_url: str | None = None
    # VERIFY: tuning numbers, not measured (docs/verify.md): how long a key set is trusted, the shortest gap
    # between refetches for an unknown kid, how long keys may be served while the issuer is down, and clock skew.
    jwks_cache_seconds: int = 600
    jwks_min_refetch_seconds: int = 60
    jwks_max_stale_seconds: int = 3600
    jwt_leeway_seconds: int = 30
    # Keys the cache token. Its own secret, never the JWT one: a security rotation must not be postponed
    # because it would invalidate every cache. None means /v1/retrieve refuses to run.
    cache_token_secret: SecretStr | None = None

    embed_dim: int = 1024
    # What vector_store records. The model is checked against the gateway at startup (ADR 0022);
    # the version is OUR corpus generation, bumped on a rebuild, and means nothing to the provider.
    # Blank until configured. Model names live in ops/litellm/config.yaml and the environment, never
    # in code. A blank value is refused wherever a vector would record it (core/enrichment/embed.py)
    # and fails the worker's startup check, so migrations and other commands do not need it.
    embedding_model: str = ""
    # e2: the guide's label leads the embedded text (ADR 0053). e3: the same, with the backfill reading
    # the title from the stored bytes (its e2 labels took a heading in chunk-id order). Older vectors
    # stay where they are and are never read; `ops/reembed.py` gives live chunks their e3 vectors.
    embedding_version: str = "e3"
    embed_batch_size: int = 64
    ingest_max_jobs: int = (
        3  # arq's 10 at once makes the provider drop connections under the classifiers
    )
    ingest_timeout_margin_seconds: int = (
        30  # the run's own deadline is this much before the queue's
    )
    ingest_job_timeout_seconds: int = (
        1800  # arq's default 300 s cancels a big guide embedding on CPU
    )
    # Retrieval (docs/06). Candidates per arm, the fusion constant, and the scope size under which an
    # exact scan beats the HNSW index (measure, do not assume: docs/12 spike).
    retrieval_candidates: int = 50
    rrf_k: int = 60
    exact_scan_below: int = 10_000
    # ADR 0058: the lexical arm searches the question's informative words. A word held by more than this
    # share of the searched chunks is not searched. VERIFY: 0.05 was fixed before it was measured, never
    # tuned (docs/verify.md). Word statistics are read again after `lexical_stats_seconds`.
    lexical_common_share: float = Field(default=0.05, gt=0, le=1)
    lexical_stats_seconds: float = Field(default=600.0, gt=0)
    # VERIFY: 0.5 is a guess, not measured (docs/verify.md). Share of the k slots reserved for the agency's own level-2 chunks (ADR 0029). A tuning number.
    # The reserve is max(1, int(k * fraction)) and NOT plain rounding: at k=1 the only slot must go to a
    # level-2 chunk, or resolution never sees the higher authority and the answer is wrong, not partial.
    level2_reserve_fraction: float = 0.5
    # VERIFY: an SOP override older than this many months is flagged (docs/verify.md, PLAN F)
    sop_stale_months: int = 18
    # VERIFY: 20 is a tuning number, not measured (docs/verify.md). Most carriers one request resolves when the
    # request names none; a cut is always reported as `truncated`, never silent.
    max_resolved_carriers: int = 20

    # Delta engine (docs/04). These are the only place the thresholds live.
    # VERIFY: 20 measured on one document with Kimi K2.5 (ADR 0032, docs/verify.md)
    classify_batch_size: int = 20  # chunks per classify call (docs/05, tier 3)
    # VERIFY: off because nothing reads its tags and it quarantined real text (ADR 0035, docs/verify.md)
    classify_enabled: bool = False
    halt_fraction: float = 0.30
    halt_min_live_chunks: int = 20
    # VERIFY: 0.5 is a guess, not measured (docs/verify.md; ADR 0048). A new document whose appetite rows
    # fell under this share of the previous one's is `rows_dropped` in the ops view. Measure after the census.
    rows_fell_ratio: float = 0.5
    # People who may declare a source prose (ADR 0048). A person's name, never a model's.
    shape_declarers: tuple[str, ...] = ("anurag",)
    retire_confirmations: int = 2
    crawl_interval_seconds: int = 21600
    # Enrichment retry (ADR 0044): a chunk quarantined because enrichment failed is tried again after
    # base, 2x, 4x ... and handed to a person after max attempts. Caps stop a corpus-wide failure from
    # becoming a retry storm: chunks per run, sources per tick.
    # VERIFY: tuning numbers, not measured (docs/verify.md)
    enrich_retry_base_seconds: int = 900
    enrich_retry_max_attempts: int = 5
    enrich_retry_max_chunks: int = 200
    enrich_retry_max_sources: int = 10
    enrich_retry_every_minutes: int = 15
    classify_max_tokens: int = (
        2000  # a normal 20-row reply was seen at 60-213 tokens; a runaway reply must be cut off
    )
    vision_max_tokens: int = 16000  # output room for a page-sized table read by a model
    # Structure reading (ADR 0056). Off until a person has checked one page per carrier (decision 8).
    structure_reading_enabled: bool = False
    structure_reads: int = 2  # reads per page; the better-checked one is kept (ADR 0056, measured)
    structure_concurrency: int = 4  # page calls at once within one ingest run
    structure_min_runs: int = 20  # a page with fewer runs is not read: too little to check
    structure_budget_seconds: int = 900  # reading stops here; unread pages keep today's chunks
    structure_dpi: int = (
        130  # small print (footnote stars, icons) needs more than the render check's 100
    )
    structure_max_px: int = (
        2000  # longest side of a page image; a slide at 130 dpi was refused (400)
    )
    # A tag for the model behind the `structure` alias, so the reader version changes when the model does
    # (ADR 0056 decision 6). No model is named here (only ops/litellm/config.yaml names models): bump
    # the tag whenever that file points `structure` at another model.
    structure_reader_model: str = "m1"
    cache_ttl_seconds: int = 3600  # a backstop only; correctness comes from the key

    # Object storage (S3 or any S3-compatible store). Unset endpoint means AWS itself.
    s3_endpoint_url: str | None = None
    s3_bucket: str = "aravali"
    s3_region: str = "us-east-1"
    s3_access_key: SecretStr | None = None
    s3_secret_key: SecretStr | None = None
    max_pdf_bytes: int = 50 * 1024 * 1024  # an untrusted upload is refused above this, unread
    max_pdf_pages: int = 400
    # A server-rendered page is a format like PDF: on, every source registered `expected_format = html`
    # is fetched and ingested; off, it is recorded `unsupported_format` and not requested (ADR 0045).
    # Never per carrier or per source. The upload API stays PDF-only either way.
    html_enabled: bool = False

    # The one-time source fetcher (ops/fetch_sources.py). A generic agent: no person, no contact.
    fetch_user_agent: str = "Aravali-fetcher/0.1"
    fetch_timeout_seconds: float = 60.0
    fetch_host_delay_seconds: float = 5.0  # between two requests to one host
    fetch_failure_strikes: int = 3  # transient failures before a source is degraded

    otel_endpoint: str | None = None

    task_models: dict[Task, TaskConfig] = Field(default_factory=_default_task_models)

    @model_validator(mode="after")
    def _embed_has_no_fallback(self) -> "Settings":
        missing = set(Task) - set(self.task_models)
        if missing:
            raise ValueError(f"task_models missing tasks: {sorted(missing)}")
        if self.task_models[Task.EMBED].fallbacks:
            raise ValueError("embed must never have a fallback (ADR 0003)")
        return self

    def _password(self, role: DbRole) -> str:
        return {
            DbRole.OWNER: self.pg_owner_password,
            DbRole.API: self.pg_api_password,
            DbRole.TENANT: self.pg_tenant_password,
            DbRole.GLOBAL: self.pg_global_password,
            DbRole.SERVICE: self.pg_service_password,
        }[role].get_secret_value()

    def dsn(self, role: DbRole, *, driver: str = "asyncpg", db: str | None = None) -> str:
        pw = quote(self._password(role), safe="")
        return (
            f"postgresql+{driver}://aravali_{role.value}:{pw}"
            f"@{self.pg_host}:{self.pg_port}/{db or self.pg_db}"
        )

    def admin_dsn(self, db: str = "postgres") -> str:
        """Superuser DSN (sync psycopg). Test harness only; never used by application code."""
        if self.pg_superuser_password is None:
            raise RuntimeError("PG_SUPERUSER_PASSWORD is not set")
        pw = quote(self.pg_superuser_password.get_secret_value(), safe="")
        return f"postgresql+psycopg://postgres:{pw}@{self.pg_host}:{self.pg_port}/{db}"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # required fields come from the environment
