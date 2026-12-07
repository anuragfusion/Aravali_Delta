"""Tenant onboarding and offboarding bodies. The new tenant's id is named in the POST body by a service
token on purpose (a service token carries no tenant); `confirm_id` is not a tenant field."""

from pydantic import BaseModel, ConfigDict

from core.models.offboarding import NewKey, OffboardReceipt


class OnboardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str
    country: str | None = "US"


class ConfirmIn(BaseModel):
    """Repeat the id from the path: an irreversible erase is never one mistyped URL."""

    model_config = ConfigDict(extra="forbid")
    confirm_id: str


class StoreOut(BaseModel):
    store: str
    deleted: int
    before: int | None
    after: int | None


class OffboardOut(BaseModel):
    tenant_id: str
    completed: bool
    stores: list[StoreOut]

    @classmethod
    def of(cls, r: OffboardReceipt) -> "OffboardOut":
        return cls(
            tenant_id=r.tenant_id, completed=r.completed,
            stores=[StoreOut(store=s.store, deleted=s.deleted, before=s.before, after=s.after) for s in r.stores],
        )  # fmt: skip


class KeyOut(BaseModel):
    task: str
    key: str  # shown once: only its hash is stored


class OnboardOut(BaseModel):
    keys: list[KeyOut]

    @classmethod
    def of(cls, keys: list[NewKey]) -> "OnboardOut":
        return cls(keys=[KeyOut(task=k.task, key=k.key) for k in keys])
