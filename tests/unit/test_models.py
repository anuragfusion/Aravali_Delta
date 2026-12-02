import time
from uuid import UUID, uuid4

import pytest

from core.models.context import GLOBAL, TenantContext, TenantContextError, is_valid_tenant_id
from core.models.ids import uuid7
from core.models.runs import Queue, RunScope, ScopeError, check_run_scope

pytestmark = pytest.mark.unit


def test_uuid7_is_version_7_and_time_ordered() -> None:
    first = uuid7()
    time.sleep(0.003)
    second = uuid7()
    assert first.version == 7 and second.version == 7
    assert first < second


@pytest.mark.parametrize("good", ["agy_abc123", "agy_a", GLOBAL])
def test_valid_tenant_ids(good: str) -> None:
    assert is_valid_tenant_id(good)


@pytest.mark.parametrize(
    "bad", ["", "agy_", "AGY_x", "agy_a:b", "agy_a*", "agy_a b", "global", "tenant_x", "agy_a\n"]
)
def test_invalid_tenant_ids(bad: str) -> None:
    assert not is_valid_tenant_id(bad)


def test_an_agency_context_can_never_be_global() -> None:
    with pytest.raises(TenantContextError):
        TenantContext(GLOBAL)


def test_a_malformed_context_cannot_be_built() -> None:
    with pytest.raises(TenantContextError):
        TenantContext("agy_a:b")


def run(queue: Queue, tenant_id: str) -> RunScope:
    return RunScope(uuid4(), tenant_id, queue, uuid4())


def test_matching_scope_passes() -> None:
    check_run_scope(Queue.TENANT, run(Queue.TENANT, "agy_a"))
    check_run_scope(Queue.GLOBAL, run(Queue.GLOBAL, GLOBAL))


def test_tenant_job_with_no_tenant_fails() -> None:
    with pytest.raises(ScopeError, match="no tenant"):
        check_run_scope(Queue.TENANT, run(Queue.TENANT, GLOBAL))


def test_global_job_carrying_a_tenant_fails() -> None:
    """The check runs in both directions or it only catches the mistake nobody makes."""
    with pytest.raises(ScopeError, match="carries a tenant"):
        check_run_scope(Queue.GLOBAL, run(Queue.GLOBAL, "agy_a"))


def test_job_on_the_wrong_queue_fails() -> None:
    with pytest.raises(ScopeError):
        check_run_scope(Queue.TENANT, run(Queue.GLOBAL, GLOBAL))
    with pytest.raises(ScopeError):
        check_run_scope(Queue.GLOBAL, run(Queue.TENANT, "agy_a"))


def test_run_ids_are_uuids() -> None:
    assert isinstance(run(Queue.TENANT, "agy_a").run_id, UUID)
