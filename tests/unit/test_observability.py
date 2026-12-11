import json
import logging
from uuid import UUID

import pytest
import structlog
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from core.observability.logging import configure_logging
from core.observability.otel import setup_tracing, span
from core.observability.trace import (
    bind_trace,
    clear_trace,
    current_trace_id,
    mint_trace_id,
    parse_trace_id,
)

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _clean() -> None:
    clear_trace()
    yield
    clear_trace()
    structlog.reset_defaults()


def last_line(capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])  # type: ignore[no-any-return]


def test_a_valid_client_trace_id_is_kept() -> None:
    tid = mint_trace_id()
    assert parse_trace_id(tid) == tid


@pytest.mark.parametrize("raw", [None, "", "not-a-uuid", "agy_x; DROP TABLE", "x" * 500])
def test_an_invalid_client_trace_id_is_replaced(raw: str | None) -> None:
    out = parse_trace_id(raw)
    assert UUID(out) and out != raw


def test_every_log_line_carries_trace_tenant_and_source(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()
    tid = mint_trace_id()
    bind_trace(tid, tenant_id="agy_a", source_id="s1")
    structlog.get_logger().info("something_happened")
    line = last_line(capsys)
    assert line["trace_id"] == tid and line["tenant_id"] == "agy_a" and line["source_id"] == "s1"
    assert current_trace_id() == tid


def test_context_keys_are_present_even_when_nothing_is_bound(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging()
    structlog.get_logger().info("unbound")
    line = last_line(capsys)
    assert {"trace_id", "tenant_id", "source_id"} <= line.keys()


@pytest.mark.parametrize("method", ["info", "warning", "error"])
def test_chunk_text_and_embeddings_are_redacted_at_info_and_above(
    method: str, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging()
    getattr(structlog.get_logger(), method)(
        "x", text="loss run for Acme", embedding=[0.1], prompt="p"
    )
    out = capsys.readouterr().out
    # the message is for a failure that was seen three times and not reproduced: show what was printed
    assert "Acme" not in out and "0.1" not in out, f"captured stdout: {out!r}"
    assert out.strip(), f"nothing was printed for {method}"
    line = json.loads(out.strip().splitlines()[-1])
    assert line["text"] == line["embedding"] == line["prompt"] == "[redacted]", f"line: {line!r}"


def test_redaction_applies_only_at_info_and_above(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(logging.DEBUG)
    structlog.get_logger().debug("x", text="visible at debug")
    assert last_line(capsys)["text"] == "visible at debug"


def test_clear_trace_removes_the_binding(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()
    bind_trace(mint_trace_id(), "agy_a")
    clear_trace()
    structlog.get_logger().info("after")
    assert last_line(capsys)["tenant_id"] is None and current_trace_id() is None


def test_spans_carry_the_trace_id() -> None:
    exporter = InMemorySpanExporter()
    provider = setup_tracing("test", exporter=exporter)
    tid = mint_trace_id()
    bind_trace(tid)
    with span("unit-of-work"):
        pass
    provider.force_flush()
    spans = exporter.get_finished_spans()
    assert spans and spans[-1].attributes["aravali.trace_id"] == tid


def test_tracing_without_an_endpoint_does_not_raise() -> None:
    setup_tracing("test-no-endpoint")
    with span("noop"):
        pass
