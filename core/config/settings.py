"""Pydantic Settings: the only place a literal threshold, limit or model alias lives.

Provider and model ids are NOT here either: they live in ops/litellm/config.yaml. Settings
holds LiteLLM *aliases* per task, so code never names a model.
"""

from decimal import Decimal
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.config.catalog import DEFAULT_PATH as DEFAULT_CATALOG_PATH
from core.config.tasks import Task

_REPO_ROOT = Path(__file__).resolve().parents[2]


class WrapGeometry(BaseModel, frozen=True):
    """Thresholds for proving a wrapped class label is printed in one column (label_wrap, rule B5).

    Distances are in line heights (the height of the run being left) unless noted.
    """

    same_line_dy: float = 0.5
    same_line_gap: float = 1.5
    next_line_dy: float = 2.2
    left_edge: float = 2.0
    column_window: float = 15.0
    marker_width: float = 0.8
    marker_reach: float = 3.0
    marker_dy: float = 0.6
    min_line_height: float = 4.0  # points
    fit_slack: float = 1.0  # points


class LabelBeside(BaseModel, frozen=True):
    """Where a key's printed label sits beside its swatch or glyph (core/chunking/label_beside.py), in
    points. Moved here unchanged from label_beside.py's literals (ADR 0055 B6, anti-loop item 1).

    Not a Settings field: the pattern path that calls label_after (legend.py, signature.py) has no
    Settings in reach, so an override could not reach it; label_beside reads these defaults.
    VERIFY (every field): fitted by eye to the pattern path's legends on a few documents (six
    carriers' layouts, ADR 0038), never measured across a corpus (docs/verify.md LABEL BESIDE).
    """

    near: float = 14.0  # VERIFY: a label starts at most this far right of its swatch
    left_slack: float = 1.0  # VERIFY: ... and at most this far left of the swatch's right edge
    min_row: float = 8.0  # VERIFY: centres within max(swatch height, this) are one row
    join: float = 12.0  # VERIFY: words closer than this on a line are one label
    same_line: float = 3.0  # VERIFY: words whose centres differ by at most this are one line
    cont_x: float = 3.0  # VERIFY: a continuation line starts this close to the label's left edge
    cont_above: float = 4.0  # VERIFY: its top at most this far above the label line's bottom
    cont_below: float = 6.0  # VERIFY: ... and at most this far below it
    cont_down: float = 2.0  # VERIFY: ... and at least this far below the label line's top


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
    # e2: the guide's label leads the embedded text (ADR 0073). e3: the same, with the backfill reading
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
    # ADR 0078: the lexical arm searches the question's informative words. A word held by more than this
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

    # VERIFY: not measured yet (docs/verify.md). How far (points) a printed status's vertical centre may sit
    # from its class label's and still be "in the row". It is MEASURED on the labelled pages, not guessed;
    # None means fail closed: no status is ever accepted as in-row.
    status_row_tol_points: float | None = None

    # VERIFY: tuned on 8 owner-labelled pages (docs/verify.md); re-measure on held-out pages before live.
    # None = off (fail closed, like status_row_tol_points): a wrapped label is never proved by geometry.
    label_wrap: WrapGeometry | None = None

    # VERIFY: not measured; None = one page at a time
    reader_concurrency: int | None = None
    # the page image a reader is sent. 130 is what the bake-off measured (ops/vision_probe.DPI); at 100
    # a dense matrix read as empty (Chubb 2025 p1: 0 classes vs 32). VERIFY: docs/verify.md
    reader_dpi: int = 130
    # Limit on the BASE64-encoded image Bedrock accepts; a bigger page is re-rendered at a lower dpi.
    # VERIFY: evidence is only Bedrock's 400 message (docs/verify.md READER IMAGE LIMIT), not its docs.
    reader_image_max_bytes: int = 5_242_880
    # The dpi below which a too-large page is not shrunk further (it is then rejected, never read as
    # text only). VERIFY: not measured.
    reader_min_dpi: int = 72
    # P2 (ADR 0052): the page reader runs in ingest ONLY on a GLOBAL document whose pattern path gives no
    # appetite draft at all. On since 2026-12-16 (owner); the gate still limits it to silent documents.
    reader_ingest_enabled: bool = True
    # The sections prompt the ingest reader uses (a change is a new reader_version, ADR 0051).
    reader_sections_prompt: str = "sections-v4"
    # Model calls per page read: a read that failed off-schema or at the gateway is asked again up to this
    # many times (ADR 0051 addendum 2026-12-15). Truncated and rejected reads are never asked again.
    reader_read_attempts: int = Field(default=2, ge=1, le=3)
    # The model behind the `extract` alias, as a tag the reader version hashes (ADR 0051 addendum): the alias
    # name is stable, so without this a model swap would put two models' rows under one reader_version.
    # tests/unit/test_reader_model_tag.py fails the build if ops/litellm/config.yaml serves another model.
    reader_model_tag: str = "haiku-5-5"
    # ADR 0058 (T4): a third page read, `tables`, on every page (D3), its replies stored under their own
    # version key (D4). Off until the owner turns it on after T5/T6; on, it replaces the mark search.
    reader_tables_enabled: bool = False

    # A drawn mark matches a swatch of its own colour only if their rendered ink shares differ by at most
    # this much (a half circle must not match a lone filled swatch). None means fail closed: with one
    # same-colour swatch no drawn mark is matched. Owner ruling 2026-12-13 (ADR 0055 ruling 4).
    # VERIFY: measured on three documents only: largest same-key spread Travelers 0.161, Chubb 0.102;
    # QBE half-vs-filled margin ~0.05 (docs/verify.md SWATCH INK BAND).
    swatch_ink_band: float | None = 0.17
    # A reader cell match whose ink distance is within this of the band's edge is a near miss, counted in
    # a signal (ADR 0055, B6). VERIFY: a proposal, not measured (docs/verify.md SWATCH INK BAND).
    swatch_ink_near_edge: float = 0.02
    # Table reader mark groups (ADR 0058 option 1): drawn cell marks of one colour are grouped by rendered
    # ink in steps of this width; a person confirms each group. None = fail closed (no drawn mark grouped).
    # VERIFY: a proposal. Same-style spread up to 0.16 measured (Travelers) splits a style into 2 groups
    # (safe: more to confirm); two styles nearer than a step can share a group (a person sees the group's
    # lowest- and highest-ink examples). docs/verify.md MARK INK STEP.
    mark_ink_step: float | None = 0.1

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
    # People who may confirm a legend entry's level (ADR 0050). A person's name, never a model's.
    legend_confirmers: tuple[str, ...] = ("anurag",)
    # The confidence a reader row carries when its level is a named human's confirmation of a wording
    # on that same document (ADR 0054). How sure the mapping is (ADR 0027): the plain-reading value.
    confirmed_level_confidence: float = 0.9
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

    # The owner's labelled pages are held OUT of the repo on purpose, so the reader cannot be tuned on
    # them. Read only by ops/, never by core/, api/ or worker/. Env var LABELS_PATH (no prefix, case
    # insensitive, so the field name is the env name). No default; a path inside the repo is refused.
    labels_path: Path | None = None

    @field_validator("labels_path")
    @classmethod
    def _labels_path_is_outside_the_repo(cls, value: Path | None) -> Path | None:
        if value is None:
            return None
        resolved = value.expanduser().resolve()
        if resolved.is_relative_to(_REPO_ROOT):
            raise ValueError("labels_path must be outside the repository")
        return resolved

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
