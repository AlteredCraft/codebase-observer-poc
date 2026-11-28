from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from relay.services.delivery import DeliveryService
from relay.services.ingest import IngestService
from relay.services.registry import RegistryService
from relay.services.replay import ReplayService
from relay.services.stats import StatsService


@dataclass(frozen=True)
class Services:
    registry: RegistryService
    ingest: IngestService
    delivery: DeliveryService
    replay: ReplayService
    stats: StatsService


def get_services(request: Request) -> Services:
    return request.app.state.services


async def read_body(request: Request) -> bytes:
    return await request.body()


ServicesDep = Annotated[Services, Depends(get_services)]
RawBody = Annotated[bytes, Depends(read_body)]
