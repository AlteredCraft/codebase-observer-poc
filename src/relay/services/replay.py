from relay.adapters.transport import SLOW_HOST
from relay.domain.errors import NotFound
from relay.domain.ports import EventRepo
from relay.services.ingest import IngestResult, IngestService
from relay.services.registry import RegistryService
from relay.telemetry import traced


class ReplayService:
    def __init__(self, events: EventRepo, registry: RegistryService, ingest: IngestService) -> None:
        self._events = events
        self._registry = registry
        self._ingest = ingest

    @traced
    def replay_event(self, event_id: str) -> IngestResult:
        event = self._events.get(event_id)
        if event is None:
            raise NotFound("event", event_id)
        return IngestResult(event=event, deliveries=self._ingest.fan_out(event))

    def slow_endpoint_ids(self) -> list[str]:
        # Planted layer violation: services reaches up into adapters for a constant.
        return [e.id for e in self._registry.list_endpoints() if SLOW_HOST in e.url]
