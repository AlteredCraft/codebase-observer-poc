from dataclasses import asdict

from fastapi import APIRouter

from relay.api.deps import ServicesDep
from relay.api.schemas import DeliveryOut, ErrorOut, StatsOut
from relay.domain.models import DeliveryStatus

deliveries = APIRouter(prefix="/deliveries", tags=["deliveries"])
stats = APIRouter(prefix="/stats", tags=["deliveries"])


@deliveries.get("")
def list_deliveries(services: ServicesDep, status: DeliveryStatus | None = None) -> list[DeliveryOut]:
    return [DeliveryOut(**asdict(delivery)) for delivery in services.delivery.find(status)]


@deliveries.post("/retry-due")
def retry_due(services: ServicesDep, force: bool = False) -> list[DeliveryOut]:
    return [DeliveryOut(**asdict(delivery)) for delivery in services.delivery.retry_due(force)]


@deliveries.get("/{delivery_id}", responses={404: {"model": ErrorOut}})
def get_delivery(delivery_id: str, services: ServicesDep) -> DeliveryOut:
    return DeliveryOut(**asdict(services.delivery.get(delivery_id)))


@stats.get("")
def get_stats(services: ServicesDep) -> StatsOut:
    return StatsOut(**asdict(services.stats.summary()))
