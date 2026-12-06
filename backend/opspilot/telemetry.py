import json
import logging
import os
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor

correlation_id = ContextVar("opspilot_correlation_id", default="")
logger = logging.getLogger("opspilot.telemetry")
tracer = trace.get_tracer("opspilot")


def configure(service_name: str):
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    if os.getenv("OPSPILOT_TRACE_STDERR", "").casefold() == "true":
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter(out=sys.stderr)))
    trace.set_tracer_provider(provider)


@contextmanager
def correlated(value: str):
    token = correlation_id.set(value)
    try:
        yield
    finally:
        correlation_id.reset(token)


def span(name: str, **attributes):
    value = correlation_id.get()
    if value:
        attributes["opspilot.correlation_id"] = value
    return tracer.start_as_current_span(
        name, attributes=attributes, record_exception=False, set_status_on_exception=False
    )


def log_event(event: str, **attributes):
    context = trace.get_current_span().get_span_context()
    logger.info(json.dumps({
        "occurred_at": datetime.now(UTC).isoformat(),
        "event": event,
        "correlation_id": correlation_id.get() or None,
        "trace_id": f"{context.trace_id:032x}" if context.is_valid else None,
        **attributes,
    }))
