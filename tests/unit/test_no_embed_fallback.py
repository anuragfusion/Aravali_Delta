"""`embed` must have no fallback (ADR 0003), and neither may `structure`: a reader version names one
model (ADR 0056). The test iterates the Task enum and checks the LOADED config, not a hardcoded key
name: a hardcoded name passes vacuously if the task is ever renamed.
"""

from pathlib import Path
from typing import Any

import pytest
import yaml

from core.config.tasks import Task
from tests.conftest import build_settings

pytestmark = pytest.mark.unit

LITELLM: dict[str, Any] = yaml.safe_load(
    (Path(__file__).resolve().parents[2] / "ops/litellm/config.yaml").read_text()
)
ALIASES = {m["model_name"] for m in LITELLM["model_list"]}
FALLBACKS: dict[str, list[str]] = {
    key: values
    for entry in LITELLM["router_settings"]["fallbacks"]
    for key, values in entry.items()
}


def test_the_task_list_is_exactly_the_documented_one() -> None:
    assert {t.value for t in Task} == {"embed", "rerank", "extract", "classify", "structure"}
    assert not {"answer", "summarise", "summarize"} & {t.value for t in Task}


@pytest.mark.parametrize("task", list(Task))
def test_every_task_alias_exists_in_the_litellm_config(task: Task) -> None:
    cfg = build_settings().task_models[task]
    assert cfg.alias in ALIASES
    for fallback in cfg.fallbacks:
        assert fallback in ALIASES


@pytest.mark.parametrize("task", list(Task))
def test_settings_and_litellm_agree_on_fallbacks(task: Task) -> None:
    cfg = build_settings().task_models[task]
    assert tuple(FALLBACKS.get(cfg.alias, [])) == cfg.fallbacks


def test_embed_has_no_fallback_in_settings() -> None:
    assert build_settings().task_models[Task.EMBED].fallbacks == ()


def test_embed_has_no_fallback_in_the_litellm_config() -> None:
    embed_alias = build_settings().task_models[Task.EMBED].alias
    assert embed_alias not in FALLBACKS
    assert all(embed_alias not in targets for targets in FALLBACKS.values())
    assert not any(a.startswith(f"{embed_alias}-") for a in ALIASES)


@pytest.mark.parametrize("task", [Task.EMBED, Task.STRUCTURE])
def test_a_one_model_task_has_no_fallback_anywhere(task: Task) -> None:
    alias = build_settings().task_models[task].alias
    assert build_settings().task_models[task].fallbacks == ()
    assert alias not in FALLBACKS
    assert all(alias not in targets for targets in FALLBACKS.values())
