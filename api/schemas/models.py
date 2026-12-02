"""Request and response models for tenant-supplied models (docs/decisions/0011).

No request model has a tenant field (invariant 18). Credentials are write-only: no response
contains a key, an alias or LiteLLM's model id.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from core.config.catalog import Catalog
from core.config.tasks import Task
from core.llm.credentials import ModelCredentials
from core.models.tenant_models import TenantModelRow


class CredentialsIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    api_key: SecretStr
    api_base: str | None = Field(default=None, max_length=300)
    api_version: str | None = Field(default=None, max_length=40)
    deployment: str | None = Field(default=None, max_length=80)
    aws_region_name: str | None = Field(default=None, max_length=40)

    def to_credentials(self) -> ModelCredentials:
        return ModelCredentials(
            self.api_key, self.api_base, self.api_version, self.deployment, self.aws_region_name
        )


class AddModelIn(CredentialsIn):
    task: Task
    catalog_id: str = Field(max_length=80)
    label: str = Field(min_length=1, max_length=80)
    activate: bool = False


class CatalogEntryOut(BaseModel):
    id: str
    provider: str
    label: str
    fields: list[str]


class CatalogOut(BaseModel):
    tasks: list[str]
    models: list[CatalogEntryOut]

    @classmethod
    def of(cls, catalog: Catalog) -> "CatalogOut":
        return cls(
            tasks=[t.value for t in catalog.tasks],
            models=[
                CatalogEntryOut(id=m.id, provider=m.provider, label=m.label, fields=list(m.fields))
                for m in catalog.models
            ],
        )


class TenantModelOut(BaseModel):
    id: UUID
    task: str
    catalog_id: str
    label: str
    is_active: bool
    created_at: datetime
    verified_at: datetime

    @classmethod
    def of(cls, row: TenantModelRow) -> "TenantModelOut":
        return cls(
            id=row.model_row_id,
            task=row.task,
            catalog_id=row.catalog_id,
            label=row.label,
            is_active=row.is_active,
            created_at=row.created_at,
            verified_at=row.verified_at,
        )
