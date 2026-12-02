from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID


@dataclass(frozen=True)
class SpendRecord:
    spend_id: UUID
    tenant_id: str
    trace_id: UUID
    task: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost: Decimal
    cost_currency: str
