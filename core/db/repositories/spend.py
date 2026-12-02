from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.spend import SpendRecord

_INSERT = text(
    """
    INSERT INTO llm_spend (spend_id, tenant_id, trace_id, task, model,
                           prompt_tokens, completion_tokens, cost, cost_currency)
    VALUES (:spend_id, :tenant_id, :trace_id, :task, :model,
            :prompt_tokens, :completion_tokens, :cost, :cost_currency)
    """
)
_SELECT = text(
    """
    SELECT spend_id, tenant_id, trace_id, task, model,
           prompt_tokens, completion_tokens, cost, cost_currency
    FROM llm_spend WHERE trace_id = :trace_id ORDER BY spend_id
    """
)


async def insert_spend(session: AsyncSession, rec: SpendRecord) -> None:
    await session.execute(_INSERT, rec.__dict__)


async def fetch_spend_by_trace(session: AsyncSession, trace_id: UUID) -> list[SpendRecord]:
    rows = await session.execute(_SELECT, {"trace_id": trace_id})
    return [SpendRecord(**r._mapping) for r in rows]
