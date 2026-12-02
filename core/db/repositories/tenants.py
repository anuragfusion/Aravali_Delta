from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def upsert_tenant(session: AsyncSession, tenant_id: str, name: str) -> None:
    """Dev and test convenience; real onboarding is Phase G. Never touches GLOBAL."""
    await session.execute(
        text(
            "INSERT INTO tenants (tenant_id, name, country, status, onboarded_at) "
            "VALUES (:t, :n, 'US', 'active', now()) ON CONFLICT (tenant_id) DO NOTHING"
        ),
        {"t": tenant_id, "n": name},
    )
