from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

Payload = dict[str, Any]


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    secret: str


@dataclass(frozen=True)
class Endpoint:
    id: str
    name: str
    url: str


@dataclass(frozen=True)
class Rule:
    id: str
    source_id: str
    endpoint_id: str
    event_pattern: str
    transform: str = "passthrough"
    transform_config: Payload = field(default_factory=dict)


@dataclass(frozen=True)
class Event:
    id: str
    source_id: str
    event_type: str
    payload: Payload
    received_at: float


class DeliveryStatus(StrEnum):
    PENDING = "pending"
    DELIVERED = "delivered"
    FAILED = "failed"
    DEAD = "dead"


@dataclass(frozen=True)
class Delivery:
    id: str
    event_id: str
    rule_id: str
    endpoint_id: str
    status: DeliveryStatus = DeliveryStatus.PENDING
    attempts: int = 0
    sent_payload: Payload | None = None
    last_status_code: int | None = None
    last_error: str | None = None
    next_attempt_at: float | None = None
