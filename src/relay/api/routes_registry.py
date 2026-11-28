from dataclasses import asdict

from fastapi import APIRouter, Response

from relay.api.deps import ServicesDep
from relay.api.schemas import EndpointIn, EndpointOut, ErrorOut, RuleIn, RuleOut, SourceIn, SourceOut

sources = APIRouter(prefix="/sources", tags=["registry"])
endpoints = APIRouter(prefix="/endpoints", tags=["registry"])
rules = APIRouter(prefix="/rules", tags=["registry"])

NOT_FOUND = {404: {"model": ErrorOut}}


@sources.post("", status_code=201)
def create_source(body: SourceIn, services: ServicesDep) -> SourceOut:
    return SourceOut(**asdict(services.registry.create_source(body.name)))


@sources.get("")
def list_sources(services: ServicesDep) -> list[SourceOut]:
    return [SourceOut(**asdict(source)) for source in services.registry.list_sources()]


@endpoints.post("", status_code=201)
def create_endpoint(body: EndpointIn, services: ServicesDep) -> EndpointOut:
    return EndpointOut(**asdict(services.registry.create_endpoint(body.name, body.url)))


@endpoints.get("")
def list_endpoints(services: ServicesDep) -> list[EndpointOut]:
    return [EndpointOut(**asdict(endpoint)) for endpoint in services.registry.list_endpoints()]


@rules.post("", status_code=201, responses=NOT_FOUND)
def create_rule(body: RuleIn, services: ServicesDep) -> RuleOut:
    rule = services.registry.create_rule(
        body.source_id, body.endpoint_id, body.event_pattern, body.transform, body.transform_config
    )
    return RuleOut(**asdict(rule))


@rules.get("")
def list_rules(services: ServicesDep) -> list[RuleOut]:
    return [RuleOut(**asdict(rule)) for rule in services.registry.list_rules()]


@rules.delete("/{rule_id}", status_code=204, responses=NOT_FOUND)
def delete_rule(rule_id: str, services: ServicesDep) -> Response:
    services.registry.delete_rule(rule_id)
    return Response(status_code=204)
