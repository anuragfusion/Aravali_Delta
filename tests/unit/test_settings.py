import pytest
from pydantic import ValidationError

from core.config.settings import DbRole, TaskConfig
from core.config.tasks import Task
from tests.conftest import build_settings

pytestmark = pytest.mark.unit


def test_dsn_uses_the_role_and_quotes_the_password() -> None:
    s = build_settings(pg_api_password="p@ss:w/rd", pg_host="db", pg_port=5432, pg_db="x")
    dsn = s.dsn(DbRole.API)
    assert dsn == "postgresql+asyncpg://aravali_api:p%40ss%3Aw%2Frd@db:5432/x"


def test_each_role_gets_its_own_login() -> None:
    s = build_settings()
    users = {s.dsn(r).split("//")[1].split(":")[0] for r in DbRole}
    assert users == {f"aravali_{r.value}" for r in DbRole}


def test_secrets_are_not_in_repr() -> None:
    s = build_settings(litellm_master_key="sk-very-secret", pg_owner_password="hunter2")
    assert "sk-very-secret" not in repr(s)
    assert "hunter2" not in repr(s)


def test_admin_dsn_requires_the_superuser_password() -> None:
    with pytest.raises(RuntimeError):
        build_settings(pg_superuser_password=None).admin_dsn()


def test_embed_with_a_fallback_is_rejected_at_load() -> None:
    models = build_settings().task_models | {
        Task.EMBED: TaskConfig(alias="embed", fallbacks=("embed-other",))
    }
    with pytest.raises(ValidationError, match="embed must never have a fallback"):
        build_settings(task_models=models)


def test_a_missing_task_is_rejected_at_load() -> None:
    models = {t: c for t, c in build_settings().task_models.items() if t is not Task.RERANK}
    with pytest.raises(ValidationError, match="missing tasks"):
        build_settings(task_models=models)


def test_required_secrets_have_no_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.config.settings import Settings

    for name in ("PG_OWNER_PASSWORD", "LITELLM_MASTER_KEY"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_classify_batch_size_is_twenty_again() -> None:
    # config tripwire, not a behaviour test. 8 was a workaround for nemotron-nano answering ONE row of a
    # batch; the classifier is now Kimi K2.5 (20 of 20 rows, ADR 0032) so the workaround is gone.
    # Lowering it again hides a model that skips rows instead of fixing it (docs/verify.md).
    assert build_settings().classify_batch_size == 20


def test_label_wrap_is_off_by_default() -> None:
    assert build_settings().label_wrap is None  # fail closed, like status_row_tol_points


def test_the_reader_renders_at_130_dpi_by_default() -> None:
    assert build_settings().reader_dpi == 130  # 100 dpi lost a dense matrix (docs/verify.md)


def test_the_bakeoff_and_the_reader_render_at_the_same_dpi() -> None:
    from ops.vision_probe import DPI

    assert build_settings().reader_dpi == DPI  # a bake-off number describes the reader only then


def test_the_reader_image_limit_defaults() -> None:
    s = build_settings()
    assert s.reader_image_max_bytes == 5_242_880  # base64 size; VERIFY row READER IMAGE LIMIT
    assert s.reader_min_dpi == 72  # unmeasured floor
