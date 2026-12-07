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


def test_classify_batch_size_is_eight() -> None:
    # real CNA guide, same classifier: batch 20 quarantined 22 of 78 chunks (the model answered ~1 row
    # of 20 and stopped), batch 8 quarantined 3 of 78. One document, so a measurement, not a proof.
    assert build_settings().classify_batch_size == 8
