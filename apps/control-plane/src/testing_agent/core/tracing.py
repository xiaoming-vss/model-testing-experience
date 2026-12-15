"""OTLP HTTP traces. Only route templates and platform identifiers enter spans."""

import os
from contextvars import ContextVar
from time import time_ns
from typing import Any

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from testing_agent.core.http_diagnostics import route_template

propagation = TraceContextTextMapPropagator()
_task: ContextVar[tuple[str, str, str] | None] = ContextVar("worker_trace", default=None)


def configure_tracing() -> None:
    if os.getenv("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT"):
        from opentelemetry import metrics
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
        from opentelemetry.sdk.resources import Resource as MetricResource

        metrics.set_meter_provider(
            MeterProvider(
                resource=MetricResource.create({"service.name": "mtx-control-plane"}),
                metric_readers=[PeriodicExportingMetricReader(OTLPMetricExporter())],
            )
        )
    if not os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"):
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": "mtx-control-plane"}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)


def traceparent() -> str | None:
    fields: dict[str, str] = {}
    propagation.inject(fields)
    return fields.get("traceparent")


def bind_task(row: Any) -> None:
    parent = getattr(row, "traceparent", None)
    if parent:
        if hasattr(row, "job_id"):
            _task.set((parent, "integration", row.job_id))
        else:
            _task.set((parent, row.domain, row.task_id))


class TraceMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers", []))
        parent = headers.get(b"traceparent", b"").decode("latin1")
        context = propagation.extract({"traceparent": parent}, context=Context())
        tracer = trace.get_tracer("mtx.http")
        token = _task.set(None)
        started = time_ns()
        status = 500

        async def observe(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            with tracer.start_as_current_span(
                "HTTP",
                kind=trace.SpanKind.SERVER,
                context=context,
                record_exception=False,
                set_status_on_exception=False,
            ) as span:
                try:
                    await self.app(scope, receive, observe)
                finally:
                    route = route_template(scope)
                    span.update_name(route)
                    span.set_attribute("http.route", route)
                    span.set_attribute("http.response.status_code", status)
                    span.set_attribute(
                        "mtx.request_id", scope.get("state", {}).get("request_id", "")
                    )
                    if status >= 500:
                        span.set_status(trace.StatusCode.ERROR)
                    task = _task.get()
                    if task:
                        origin, domain, identifier = task
                        attrs = {"mtx.domain": domain, "mtx.task_id": identifier}
                        span.set_attributes(attrs)
                        # Link independent Worker HTTP requests back to the creating request.
                        event = tracer.start_span(
                            "worker " + route,
                            start_time=started,
                            context=propagation.extract({"traceparent": origin}, context=Context()),
                            links=[trace.Link(span.get_span_context())],
                            attributes={**attrs, "http.response.status_code": status},
                        )
                        if status >= 400:
                            event.set_status(trace.StatusCode.ERROR)
                        event.end()
        finally:
            _task.reset(token)
