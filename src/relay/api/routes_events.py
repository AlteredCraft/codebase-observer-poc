from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Header

from relay.api.deps import RawBody, ServicesDep
from relay.api.schemas import DeliveryOut, ErrorOut, EventOut, IngestOut
from relay.services.ingest import IngestResult

ingest = APIRouter(prefix="/ingest", tags=["events"])
events = APIRouter(prefix="/events", tags=["events"])

JSON_OBJECT_BODY = {
    "requestBody": {
        "required": True,
        "content": {"application/json": {"schema": {"type": "object"}}},
    }
}
ERRORS = {401: {"model": ErrorOut}, 404: {"model": ErrorOut}}


def to_ingest_out(result: IngestResult) -> IngestOut:
    return IngestOut(
        event=EventOut(**asdict(result.event)),
        deliveries=[DeliveryOut(**asdict(delivery)) for delivery in result.deliveries],
    )


@ingest.post("/{source_id}", status_code=202, responses=ERRORS, openapi_extra=JSON_OBJECT_BODY)
def ingest_event(
    source_id: str,
    body: RawBody,
    services: ServicesDep,
    x_event_type: Annotated[str, Header(min_length=1, max_length=120)],
    x_signature: Annotated[str, Header(max_length=200)],
) -> IngestOut:
    return to_ingest_out(services.ingest.ingest(source_id, x_event_type, body, x_signature))


@events.post("/{event_id}/replay", status_code=202, responses={404: {"model": ErrorOut}})
def replay_event(event_id: str, services: ServicesDep) -> IngestOut:
    return to_ingest_out(services.replay.replay_event(event_id))
