"""
OpenTelemetry Setup — distributed tracing for the CRM backend.

Instruments:
  - FastAPI (HTTP spans for every request)
  - SQLAlchemy (DB query spans)

Exports traces via OTLP gRPC to an OpenTelemetry Collector
(e.g. Jaeger, Grafana Tempo, AWS X-Ray via ADOT).

Enabled only when OTEL_ENABLED=true in the environment.
In development/test, set OTEL_ENABLED=false to skip all tracing overhead.
"""
import logging
from fastapi import FastAPI

from app.core.config import settings

logger = logging.getLogger(__name__)


def setup_telemetry(app: FastAPI) -> None:
    """
    Configure and start OpenTelemetry tracing.
    Called once during app startup in lifespan().
    Does nothing when OTEL_ENABLED=false.
    """
    if not settings.OTEL_ENABLED:
        logger.info("[OTEL] Tracing disabled (OTEL_ENABLED=false). Skipping setup.")
        return

    try:
        from opentelemetry import trace
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.sdk.resources import Resource, SERVICE_NAME
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

        # Resource identifies this service in the trace backend
        resource = Resource.create({SERVICE_NAME: settings.OTEL_SERVICE_NAME})

        # Tracer provider wires everything together
        provider = TracerProvider(resource=resource)

        # OTLP gRPC exporter — sends spans to collector
        exporter = OTLPSpanExporter(endpoint=settings.OTEL_EXPORTER_OTLP_ENDPOINT)
        provider.add_span_processor(BatchSpanProcessor(exporter))

        # Set as the global tracer provider
        trace.set_tracer_provider(provider)

        # Auto-instrument FastAPI (adds span for every HTTP request)
        FastAPIInstrumentor.instrument_app(app)

        # Auto-instrument SQLAlchemy (adds span for every DB query)
        from app.db.session import engine
        SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine)

        logger.info(
            f"[OTEL] Tracing enabled → exporting to {settings.OTEL_EXPORTER_OTLP_ENDPOINT} "
            f"as service '{settings.OTEL_SERVICE_NAME}'"
        )

    except ImportError as e:
        logger.warning(
            f"[OTEL] OpenTelemetry packages not installed ({e}). "
            "Install opentelemetry-sdk and related packages to enable tracing."
        )
    except Exception as e:
        logger.error(f"[OTEL] Failed to initialize tracing: {e}", exc_info=True)
