"""A local KMS stand-in. There is no real KMS yet (docs/verify.md): this only names a key per tenant so
onboarding and offboarding record, and revoke, something. It protects nothing. Replace with the cloud
KMS adapter before a real tenant is onboarded."""

from core.models.ids import uuid7


class LocalKeyManager:
    async def create_key(self, tenant_id: str) -> str:
        return f"local-{tenant_id}-{uuid7()}"

    async def revoke_key(self, key_id: str) -> None:
        return None
