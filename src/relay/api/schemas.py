from typing import Any

from pydantic import BaseModel, Field

from relay.domain.models import DeliveryStatus


class SourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class SourceOut(BaseModel):
    id: str
    name: str
    secret: str


class EndpointIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=1, max_length=500)


class EndpointOut(BaseModel):
    id: str
    name: str
    url: str


class RuleIn(BaseModel):
    source_id: str
    endpoint_id: str
    event_pattern: str = Field(min_length=1, max_length=120)
    transform: str = "passthrough"
    transform_config: dict[str, Any] = Field(default_factory=dict)


class RuleOut(RuleIn):
    id: str


class EventOut(BaseModel):
    id: str
    source_id: str
    event_type: str
    payload: dict[str, Any]
    received_at: float


class DeliveryOut(BaseModel):
    id: str
    event_id: str
    rule_id: str
    endpoint_id: str
    status: DeliveryStatus
    attempts: int
    sent_payload: dict[str, Any] | None
    last_status_code: int | None
    last_error: str | None
    next_attempt_at: float | None


class IngestOut(BaseModel):
    event: EventOut
    deliveries: list[DeliveryOut]


class StatsOut(BaseModel):
    events: int
    deliveries: dict[str, int]


class ErrorOut(BaseModel):
    detail: str
