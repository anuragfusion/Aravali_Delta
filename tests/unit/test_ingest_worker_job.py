"""The ingest job turns a transient gateway failure into an arq Retry, not a dead run."""

from typing import Any
from uuid import uuid4

import pytest
from arq import Retry

import worker.jobs.ingest as job
from core.llm.errors import GatewayError
from core.models.ingest import IngestResult

pytestmark = pytest.mark.unit


class Settings:
    ingest_job_timeout_seconds = 1800
    ingest_timeout_margin_seconds = 30


class Res:
    queue, engine, gateway, store, settings = None, None, None, None, Settings()


async def test_a_gateway_failure_is_retried_later_not_left_as_a_failed_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def down(*_: Any, **__: Any) -> IngestResult:
        raise GatewayError("classify call failed: HTTPStatusError")

    monkeypatch.setattr(job, "run_ingest_bounded", down)
    with pytest.raises(Retry) as err:
        await job.ingest_job({"res": Res()}, str(uuid4()))
    assert err.value.defer_score == job.GATEWAY_RETRY_SECONDS * 1000


async def test_a_finished_run_returns_its_outcome(monkeypatch: pytest.MonkeyPatch) -> None:
    async def ok(*_: Any, **__: Any) -> IngestResult:
        return IngestResult("ok")

    monkeypatch.setattr(job, "run_ingest_bounded", ok)
    assert await job.ingest_job({"res": Res()}, str(uuid4())) == "ok"


async def test_the_run_gets_its_own_deadline_a_margin_before_the_queues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[float] = []

    async def spy(_d: Any, _run: Any, seconds: float) -> IngestResult:
        seen.append(seconds)
        return IngestResult("ok")

    monkeypatch.setattr(job, "run_ingest_bounded", spy)
    await job.ingest_job({"res": Res()}, str(uuid4()))
    assert seen == [1770]  # so the run can write its own `timeout` before arq cancels it
