from relay.domain.errors import NotFound, ValidationFailed
from relay.domain.models import Endpoint, Payload, Rule, Source
from relay.domain.ports import IdGenerator, RegistryRepo
from relay.domain.transforms import known_transforms
from relay.telemetry import traced


class RegistryService:
    def __init__(self, repo: RegistryRepo, ids: IdGenerator) -> None:
        self._repo = repo
        self._ids = ids

    @traced
    def create_source(self, name: str) -> Source:
        source = Source(id=self._ids.new_id(), name=name, secret=self._ids.new_secret())
        self._repo.add_source(source)
        return source

    def list_sources(self) -> list[Source]:
        return self._repo.list_sources()

    def require_source(self, source_id: str) -> Source:
        source = self._repo.get_source(source_id)
        if source is None:
            raise NotFound("source", source_id)
        return source

    @traced
    def create_endpoint(self, name: str, url: str) -> Endpoint:
        endpoint = Endpoint(id=self._ids.new_id(), name=name, url=url)
        self._repo.add_endpoint(endpoint)
        return endpoint

    def list_endpoints(self) -> list[Endpoint]:
        return self._repo.list_endpoints()

    def require_endpoint(self, endpoint_id: str) -> Endpoint:
        endpoint = self._repo.get_endpoint(endpoint_id)
        if endpoint is None:
            raise NotFound("endpoint", endpoint_id)
        return endpoint

    @traced
    def create_rule(
        self,
        source_id: str,
        endpoint_id: str,
        event_pattern: str,
        transform: str,
        transform_config: Payload,
    ) -> Rule:
        self.require_source(source_id)
        self.require_endpoint(endpoint_id)
        if transform not in known_transforms():
            raise ValidationFailed(f"unknown transform {transform!r}")
        rule = Rule(
            id=self._ids.new_id(),
            source_id=source_id,
            endpoint_id=endpoint_id,
            event_pattern=event_pattern,
            transform=transform,
            transform_config=transform_config,
        )
        self._repo.add_rule(rule)
        return rule

    def list_rules(self) -> list[Rule]:
        return self._repo.list_rules()

    def require_rule(self, rule_id: str) -> Rule:
        rule = self._repo.get_rule(rule_id)
        if rule is None:
            raise NotFound("rule", rule_id)
        return rule

    def delete_rule(self, rule_id: str) -> None:
        if not self._repo.delete_rule(rule_id):
            raise NotFound("rule", rule_id)
