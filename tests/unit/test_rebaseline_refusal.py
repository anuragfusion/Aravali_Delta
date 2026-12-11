"""Which re-baselines are refused (ADR 0040), and the one exception its addendum adds: a verified
release of a halted re-baseline may re-read the halted source (parser plan D10). Fictitious ids."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from core.hashing.rebaseline import rebaseline_refusal
from core.models.ingest import DocumentRow, IngestRequest, SourceRow, Versions
from core.models.runs import RunInput

pytestmark = pytest.mark.unit
LATEST = DocumentRow(uuid4(), "raw-1", "content-1", 1)
LAST = Versions("parser-c7", "n1")


def req(raw: str = "raw-1", release_of: object = None) -> IngestRequest:
    return IngestRequest(
        uuid4(), uuid4(), raw, "content-1", (), "parser-c8", "n1", datetime(2026, 1, 1, tzinfo=UTC),
        rebaseline=True, release_of=release_of,  # type: ignore[arg-type]
    )  # fmt: skip


def source(status: str) -> SourceRow:
    return SourceRow(uuid4(), "GLOBAL", "carrier_site", None, status)


def test_a_rebaseline_of_a_halted_source_is_refused_until_the_halt_is_reviewed() -> None:
    assert rebaseline_refusal(req(), source("halted"), LATEST, LAST) == "rebaseline_source_halted"


def test_a_verified_release_of_the_halt_may_re_read_the_halted_source() -> None:
    assert rebaseline_refusal(req(release_of=uuid4()), source("halted"), LATEST, LAST) is None


def test_a_release_lifts_no_other_refusal() -> None:
    released = req(release_of=uuid4())
    assert rebaseline_refusal(released, source("disabled"), LATEST, LAST) == (
        "rebaseline_source_disabled"
    )
    changed = req(raw="raw-2", release_of=uuid4())
    assert rebaseline_refusal(changed, source("halted"), LATEST, LAST) == "rebaseline_bytes_changed"


def test_a_release_run_does_what_the_run_it_releases_did() -> None:
    assert RunInput(uuid4(), "k", "release", uuid4(), "rebaseline").effective_mode == "rebaseline"
    assert RunInput(uuid4(), "k", "rebaseline").effective_mode == "rebaseline"
    assert RunInput(uuid4(), "k", "release", uuid4(), "normal").effective_mode == "normal"
