"""Composition root: the only place that knows which adapter backs which port."""

import os
import random
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from relay.adapters.sqlite.db import Database
from relay.adapters.sqlite.deliveries import SqliteDeliveryRepo
from relay.adapters.sqlite.events import SqliteEventRepo
from relay.adapters.sqlite.registry import SqliteRegistryRepo
from relay.adapters.system import RandomIds, SystemClock
from relay.adapters.transport import SimulatedTransport
from relay.api.app import create_app
from relay.api.deps import Services
from relay.domain.retry import RetryPolicy
from relay.services.delivery import DeliveryService
from relay.services.ingest import IngestService
from relay.services.registry import RegistryService
from relay.services.replay import ReplayService
from relay.services.stats import StatsService


def build_container(
    db_path: Path,
    seed: int | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Services:
    db = Database(db_path)
    registry_repo = SqliteRegistryRepo(db)
    events = SqliteEventRepo(db)
    deliveries = SqliteDeliveryRepo(db)
    clock = SystemClock()
    ids = RandomIds()
    transport = SimulatedTransport(random.Random(seed), sleep)

    registry = RegistryService(registry_repo, ids)
    delivery = DeliveryService(
        registry, events, deliveries, transport, clock, ids, RetryPolicy()
    )
    ingest = IngestService(registry, events, delivery, clock, ids)
    return Services(
        registry=registry,
        ingest=ingest,
        delivery=delivery,
        replay=ReplayService(events, registry, ingest),
        stats=StatsService(events, deliveries),
    )


def git_revision() -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return "uncommitted"
    return result.stdout.strip()


def configure_telemetry() -> None:
    """Export spans over OTLP when OTEL_EXPORTER_OTLP_ENDPOINT is set. The git
    SHA goes on the resource so a span's file and line resolve to one revision."""
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return
    resource = Resource.create(
        {"service.name": "relay", "vcs.ref.head.revision": git_revision()}
    )
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(), schedule_delay_millis=1000))
    trace.set_tracer_provider(provider)


def create_app_from_env() -> FastAPI:
    configure_telemetry()
    db_path = Path(os.environ.get("RELAY_DB", "relay.db"))
    return create_app(build_container(db_path))


def main() -> None:
    import uvicorn

    port = int(os.environ.get("RELAY_PORT", "8000"))
    uvicorn.run(create_app_from_env(), host="127.0.0.1", port=port, log_level="warning")
