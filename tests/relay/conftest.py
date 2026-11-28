import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from relay.api.app import create_app
from relay.bootstrap import build_container
from relay.domain.signing import sign


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    container = build_container(db_path=tmp_path / "relay.db", seed=7, sleep=lambda _s: None)
    return TestClient(create_app(container))


@pytest.fixture
def send_event(client: TestClient):
    def _send(source: dict, event_type: str, payload: dict, signature: str | None = None):
        body = json.dumps(payload).encode()
        headers = {
            "X-Event-Type": event_type,
            "X-Signature": signature if signature is not None else sign(source["secret"], body),
            "Content-Type": "application/json",
        }
        return client.post(f"/ingest/{source['id']}", content=body, headers=headers)

    return _send


@pytest.fixture
def wiring(client: TestClient):
    """One source routed to one endpoint per simulated host behaviour."""

    def _wire(host: str = "ok.test", pattern: str = "*", transform: str = "passthrough", config=None):
        source = client.post("/sources", json={"name": "github"}).json()
        endpoint = client.post(
            "/endpoints", json={"name": host, "url": f"https://{host}/hook"}
        ).json()
        rule = client.post(
            "/rules",
            json={
                "source_id": source["id"],
                "endpoint_id": endpoint["id"],
                "event_pattern": pattern,
                "transform": transform,
                "transform_config": config or {},
            },
        ).json()
        return source, endpoint, rule

    return _wire
