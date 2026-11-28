from dataclasses import replace

from relay.domain.errors import NotFound
from relay.domain.models import Delivery, DeliveryStatus, Event, Rule
from relay.domain.ports import Clock, DeliveryRepo, EventRepo, IdGenerator, Transport
from relay.domain.retry import RetryPolicy
from relay.domain.transforms import apply_transform
from relay.services.registry import RegistryService
from relay.telemetry import traced


class DeliveryService:
    def __init__(
        self,
        registry: RegistryService,
        events: EventRepo,
        deliveries: DeliveryRepo,
        transport: Transport,
        clock: Clock,
        ids: IdGenerator,
        policy: RetryPolicy,
    ) -> None:
        self._registry = registry
        self._events = events
        self._deliveries = deliveries
        self._transport = transport
        self._clock = clock
        self._ids = ids
        self._policy = policy

    @traced
    def dispatch(self, event: Event, rule: Rule) -> Delivery:
        delivery = Delivery(
            id=self._ids.new_id(),
            event_id=event.id,
            rule_id=rule.id,
            endpoint_id=rule.endpoint_id,
        )
        return self.attempt(delivery, event, rule)

    @traced
    def attempt(self, delivery: Delivery, event: Event, rule: Rule) -> Delivery:
        endpoint = self._registry.require_endpoint(delivery.endpoint_id)
        payload = apply_transform(rule.transform, event.payload, rule.transform_config)
        attempts = delivery.attempts + 1
        status_code: int | None = None
        error: str | None = None
        try:
            status_code = self._transport.send(endpoint.url, payload)
        except ConnectionError as exc:
            error = str(exc)
        if status_code is not None and status_code < 300:
            outcome = replace(
                delivery,
                status=DeliveryStatus.DELIVERED,
                attempts=attempts,
                sent_payload=payload,
                last_status_code=status_code,
                last_error=None,
                next_attempt_at=None,
            )
        else:
            outcome = self._failed(delivery, attempts, status_code, error)
        self._deliveries.save(outcome)
        return outcome

    def _failed(
        self, delivery: Delivery, attempts: int, status_code: int | None, error: str | None
    ) -> Delivery:
        retry = self._policy.should_retry(attempts)
        return replace(
            delivery,
            status=DeliveryStatus.FAILED if retry else DeliveryStatus.DEAD,
            attempts=attempts,
            last_status_code=status_code,
            last_error=error or f"endpoint answered {status_code}",
            next_attempt_at=self._clock.now() + self._policy.next_delay(attempts) if retry else None,
        )

    @traced
    def retry_due(self, force: bool = False) -> list[Delivery]:
        """Re-attempt failed deliveries whose backoff has elapsed (all of them when forced)."""
        retried = []
        for delivery in self._deliveries.due(None if force else self._clock.now()):
            event = self._events.get(delivery.event_id)
            if event is None:
                continue
            rule = self._registry.require_rule(delivery.rule_id)
            retried.append(self.attempt(delivery, event, rule))
        return retried

    def get(self, delivery_id: str) -> Delivery:
        delivery = self._deliveries.get(delivery_id)
        if delivery is None:
            raise NotFound("delivery", delivery_id)
        return delivery

    def find(self, status: DeliveryStatus | None = None) -> list[Delivery]:
        return self._deliveries.find(status)
