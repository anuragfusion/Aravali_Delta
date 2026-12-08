"""The enrich-retry schedule (ADR 0044): the GLOBAL worker ticks; nothing schedules a re-enrich of live
chunks, which is an operator's act."""

import pytest

from worker.main import GlobalWorkerSettings, TenantWorkerSettings

pytestmark = pytest.mark.unit


def test_only_the_global_worker_ticks_and_only_the_retry() -> None:
    assert [c.name for c in GlobalWorkerSettings.cron_jobs] == ["cron:enrich_retry_tick"]
    assert getattr(TenantWorkerSettings, "cron_jobs", []) == []


def test_no_schedule_re_enriches_live_chunks() -> None:
    import inspect

    import worker.jobs.enrich_retry as job

    assert '"re_enrich"' not in inspect.getsource(job)
