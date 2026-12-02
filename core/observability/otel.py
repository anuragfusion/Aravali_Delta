"""OpenTelemetry setup. Spans carry trace_id as an attribute so the join in docs/09 works."""

from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter

from core.observability.trace import current_trace_id

_provider: TracerProvider | None = None


def setup_tracing(
    service: str, endpoint: str | None = None, exporter: SpanExporter | None = None
) -> TracerProvider:
    """Optional locally (no endpoint = spans are created but go nowhere), required in staging."""
    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    if exporter is None and endpoint:
        exporter = OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces")
    if exporter is not None:
        provider.add_span_processor(BatchSpanProcessor(exporter))
    global _provider
    _provider = provider
    trace.set_tracer_provider(provider)  # first call wins process-wide; span() uses ours directly
    return provider


@contextmanager
def span(name: str) -> Iterator[trace.Span]:
    tracer = (_provider or trace.get_tracer_provider()).get_tracer("aravali")
    with tracer.start_as_current_span(name) as sp:
        trace_id = current_trace_id()
        if trace_id:
            sp.set_attribute("aravali.trace_id", trace_id)
        yield sp
