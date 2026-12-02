"""The model catalog: the only models a tenant may register (docs/decisions/0011).

The file is data (`ops/model_catalog.yaml`); this module validates it at startup so a typo fails
the service immediately instead of surfacing as a broken dropdown.
"""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from core.config.tasks import Task

Field = Literal["api_key", "api_base", "api_version", "deployment", "aws_region_name"]
BYO_TASKS: frozenset[Task] = frozenset({Task.EXTRACT, Task.CLASSIFY})
DEFAULT_PATH = Path(__file__).resolve().parents[2] / "ops" / "model_catalog.yaml"


class CatalogEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    provider: str
    label: str
    litellm_model: str
    fields: tuple[Field, ...]
    api_base_suffix: str | None = None  # required host suffix for a tenant-supplied base URL

    @model_validator(mode="after")
    def _consistent(self) -> "CatalogEntry":
        if "api_key" not in self.fields:
            raise ValueError(f"{self.id}: every entry needs api_key")
        if ("{deployment}" in self.litellm_model) != ("deployment" in self.fields):
            raise ValueError(f"{self.id}: {{deployment}} and the deployment field go together")
        if ("api_base" in self.fields) != (self.api_base_suffix is not None):
            raise ValueError(f"{self.id}: a tenant-supplied api_base needs api_base_suffix")
        return self


class Catalog(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    tasks: tuple[Task, ...]
    models: tuple[CatalogEntry, ...]

    @field_validator("tasks")
    @classmethod
    def _only_byo_tasks(cls, tasks: tuple[Task, ...]) -> tuple[Task, ...]:
        if not tasks or not set(tasks) <= BYO_TASKS:
            raise ValueError(f"tenant models are limited to {sorted(t.value for t in BYO_TASKS)}")
        return tasks

    @model_validator(mode="after")
    def _unique_ids(self) -> "Catalog":
        ids = [m.id for m in self.models]
        if len(ids) != len(set(ids)):
            raise ValueError("catalog ids must be unique")
        return self

    def entry(self, catalog_id: str) -> CatalogEntry | None:
        return next((m for m in self.models if m.id == catalog_id), None)


def load_catalog(path: Path = DEFAULT_PATH) -> Catalog:
    return Catalog.model_validate(yaml.safe_load(path.read_text()))
