"""A failed page read is asked again, but only for a failure that may work next time (ADR 0051
addendum 2026-12-15). Fictitious words only; the fake gateway fails a set number of times."""

from typing import Any

import pytest

from core.enrichment import read_document as rd
from core.enrichment.read_document import ReadConfig, read_document
from core.llm.errors import GatewayError, OffSchemaError, OutputTruncatedError
from tests.unit.test_read_document import CTX, SCOPE, Fake, chunk, doc


class Flaky(Fake):
    """Raises `err` for the first `times` calls of (page, kind), then answers normally."""

    def __init__(self, err: Exception, times: int, key: tuple[int, str] = (1, "sections")) -> None:
        super().__init__()
        self.err, self.times, self.key = err, times, key

    async def llm_extract_page(self, system: str, data_text: str, schema: Any, scope: Any,
                               images: tuple[bytes, ...] = ()) -> Any:  # fmt: skip
        n = sum(c == self.key for c in self.calls)
        self.fail = {self.key: self.err} if n < self.times else {}
        return await super().llm_extract_page(system, data_text, schema, scope, images)


def cfg(attempts: int = 2) -> ReadConfig:
    return ReadConfig(scope=SCOPE, alias="alias-1", ctx=CTX, attempts=attempts)


async def one(g: Flaky, attempts: int = 2) -> Any:
    return await rd.read_missing(g, doc(1), None, cfg(attempts), {})  # type: ignore[arg-type]


@pytest.mark.parametrize("err", [OffSchemaError("x"), GatewayError("x")])
async def test_a_read_that_fails_once_then_works_gives_a_reading_and_two_calls(
    err: Exception,
) -> None:
    g = Flaky(err, 1)
    pairs, new = await one(g)
    assert g.calls.count((1, "sections")) == 2 and pairs[1][0].reading is not None
    assert pairs[1][0].failure is None and pairs[1][0].attempts == 2
    assert (1, "sections") in new  # a recovered read is stored


async def test_a_read_that_always_fails_stays_unread_after_exactly_attempts_calls() -> None:
    for attempts in (1, 2, 3):
        g = Flaky(OffSchemaError("x"), 99)
        pairs, new = await one(g, attempts)
        assert g.calls.count((1, "sections")) == attempts
        assert pairs[1][0].reading is None and pairs[1][0].failure == "off_schema"
        assert (1, "sections") not in new  # a still-failing read is not stored


@pytest.mark.parametrize("err", [OutputTruncatedError("x"), GatewayError("x", status=400)])
async def test_truncated_and_rejected_are_never_retried(err: Exception) -> None:
    g = Flaky(err, 99)
    pairs, _ = await one(g, 3)
    assert g.calls.count((1, "sections")) == 1 and pairs[1][0].attempts == 1
    assert pairs[1][0].failure in ("truncated", "rejected")


async def test_one_attempt_is_todays_behaviour_exactly() -> None:
    g = Flaky(OffSchemaError("x"), 1)
    pairs, _ = await one(g, 1)
    assert g.calls.count((1, "sections")) == 1 and pairs[1][0].failure == "off_schema"


async def test_a_stored_half_makes_no_model_call_even_with_retries() -> None:
    g = Fake()
    d = doc(1)
    pairs, _ = await rd.read_missing(g, d, None, cfg(), {})  # type: ignore[arg-type]
    stored = {(n, k): v for n, p in pairs.items() for k, v in rd.save_pair(p).items()}
    g2 = Flaky(OffSchemaError("x"), 99)
    await rd.read_missing(g2, d, None, cfg(3), stored)  # type: ignore[arg-type]
    assert g2.calls == []


async def test_the_legend_half_is_retried_too_and_counted() -> None:
    g = Flaky(OffSchemaError("x"), 1, key=(1, "legend"))
    r = await read_document(g, doc(1), None, [chunk(1)], cfg())  # type: ignore[arg-type]
    assert g.calls.count((1, "legend")) == 2
    assert r.unread_pages == () and r.counts["reads_retried"] == 1


async def test_reads_retried_is_zero_when_nothing_failed_and_the_version_is_unchanged() -> None:
    r = await read_document(Fake(), doc(2), None, [chunk(1)], cfg())  # type: ignore[arg-type]
    assert r.counts["reads_retried"] == 0
    assert (
        r.reader_version == (await read_document(Fake(), doc(2), None, [], cfg(1))).reader_version
    )
