from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class TenantModelRow:
    """A saved tenant model. There is deliberately no key field: Aravali never holds it."""

    model_row_id: UUID
    tenant_id: str
    task: str
    catalog_id: str
    label: str
    alias: str
    litellm_model_id: str
    is_active: bool
    created_at: datetime
    verified_at: datetime
