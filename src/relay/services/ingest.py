import json
from dataclasses import dataclass

from relay.domain.errors import InvalidSignature, ValidationFailed
from relay.domain.matching import select_rules
from relay.domain.models import Delivery, Event, Payload
from relay.domain.ports import Clock, EventRepo, IdGenerator
from relay.domain.signing import verify
from relay.services.delivery import DeliveryService
from relay.services.registry import RegistryService
from relay.telemetry import traced


@dataclass(frozen=True)
class IngestResult:
    event: Event
    deliveries: list[Delivery]


def parse_payload(body: bytes) -> Payload:
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise ValidationFailed("body is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise ValidationFailed("payload must be a JSON object")
    return payload


class IngestService:
    def __init__(
        self,
        registry: RegistryService,
        events: EventRepo,
        delivery: DeliveryService,
        clock: Clock,
        ids: IdGenerator,
    ) -> None:
        self._registry = registry
        self._events = events
        self._delivery = delivery
        self._clock = clock
        self._ids = ids

    @traced
    def ingest(self, source_id: str, event_type: str, body: bytes, signature: str) -> IngestResult:
        source = self._registry.require_source(source_id)
        if not verify(source.secret, body, signature):
            raise InvalidSignature("signature does not match the source secret")
        event = Event(
            id=self._ids.new_id(),
            source_id=source.id,
            event_type=event_type,
            payload=parse_payload(body),
            received_at=self._clock.now(),
        )
        self._events.add(event)
        return IngestResult(event=event, deliveries=self.fan_out(event))

    def fan_out(self, event: Event) -> list[Delivery]:
        rules = select_rules(self._registry.list_rules(), event)
        return [self._delivery.dispatch(event, rule) for rule in rules]
