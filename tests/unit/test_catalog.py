import pytest
from pydantic import ValidationError

from core.config.catalog import Catalog, CatalogEntry, load_catalog
from core.config.tasks import Task

pytestmark = pytest.mark.unit


def entry(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "id": "e1",
        "provider": "openai",
        "label": "E1",
        "litellm_model": "openai/x",
        "fields": ["api_key"],
    }
    return base | over


def test_the_shipped_catalog_loads_and_is_well_formed() -> None:
    cat = load_catalog()
    assert set(cat.tasks) == {Task.EXTRACT, Task.CLASSIFY}
    assert len(cat.models) > 10
    assert {m.provider for m in cat.models} >= {"openai", "anthropic", "gemini", "azure", "bedrock"}
    assert all("api_key" in m.fields for m in cat.models)


def test_azure_entry_asks_for_a_deployment_and_pins_the_host_suffix() -> None:
    azure = next(m for m in load_catalog().models if m.provider == "azure")
    assert "{deployment}" in azure.litellm_model
    assert {"deployment", "api_base", "api_version"} <= set(azure.fields)
    assert azure.api_base_suffix == ".openai.azure.com"


def test_embeddings_and_rerank_can_never_be_tenant_supplied() -> None:
    for tasks in (["embed"], ["rerank"], ["extract", "embed"], []):
        with pytest.raises(ValidationError):
            Catalog.model_validate({"tasks": tasks, "models": [entry()]})


def test_an_entry_without_an_api_key_is_rejected() -> None:
    with pytest.raises(ValidationError, match="api_key"):
        CatalogEntry.model_validate(entry(fields=["api_version"]))


def test_deployment_placeholder_and_field_go_together() -> None:
    with pytest.raises(ValidationError):
        CatalogEntry.model_validate(entry(litellm_model="azure/{deployment}"))
    with pytest.raises(ValidationError):
        CatalogEntry.model_validate(entry(fields=["api_key", "deployment"]))


def test_a_tenant_supplied_base_url_requires_a_host_suffix() -> None:
    with pytest.raises(ValidationError, match="api_base_suffix"):
        CatalogEntry.model_validate(entry(fields=["api_key", "api_base"]))


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        CatalogEntry.model_validate(entry(fields=["api_key", "secret_sauce"]))
    with pytest.raises(ValidationError):
        CatalogEntry.model_validate(entry(surprise=1))


def test_duplicate_ids_are_rejected() -> None:
    with pytest.raises(ValidationError, match="unique"):
        Catalog.model_validate({"tasks": ["extract"], "models": [entry(), entry()]})


def test_lookup_by_id() -> None:
    cat = load_catalog()
    assert cat.entry(cat.models[0].id) == cat.models[0]
    assert cat.entry("nope") is None
