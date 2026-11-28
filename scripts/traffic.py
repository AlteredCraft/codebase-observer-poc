"""Sends a mix of requests to a running relay so the live overlay has data.

    uv run python scripts/traffic.py --events 150
"""

import argparse
import json
import random

import httpx

from relay.domain.signing import sign

HOSTS = ["ok.test", "ok.test", "slow.test", "flaky.test", "down.test"]
EVENT_TYPES = ["order.created", "order.paid", "user.created", "invoice.failed"]
TRANSFORMS = [
    ("passthrough", {}),
    ("pick", {"fields": ["id", "total"]}),
    ("redact", {"fields": ["email"]}),
    ("envelope", {"key": "data"}),
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--events", type=int, default=150)
    parser.add_argument("--seed", type=int, default=3)
    args = parser.parse_args()
    rng = random.Random(args.seed)

    with httpx.Client(base_url=args.base_url, timeout=30) as client:
        sources = [client.post("/sources", json={"name": name}).json() for name in ("shop", "billing")]
        for index, host in enumerate(HOSTS):
            endpoint = client.post("/endpoints", json={"name": host, "url": f"https://{host}/hook"}).json()
            transform, config = TRANSFORMS[index % len(TRANSFORMS)]
            client.post(
                "/rules",
                json={
                    "source_id": sources[index % len(sources)]["id"],
                    "endpoint_id": endpoint["id"],
                    "event_pattern": "order.*" if index % 2 else "*",
                    "transform": transform,
                    "transform_config": config,
                },
            )

        event_ids = []
        for number in range(args.events):
            source = rng.choice(sources)
            body = json.dumps({"id": number, "total": rng.randint(5, 500), "email": "a@example.com"}).encode()
            roll = rng.random()
            signature = "bad-signature" if roll < 0.05 else sign(source["secret"], body)
            source_id = "unknown" if 0.05 <= roll < 0.08 else source["id"]
            response = client.post(
                f"/ingest/{source_id}",
                content=body,
                headers={"X-Event-Type": rng.choice(EVENT_TYPES), "X-Signature": signature},
            )
            if response.status_code == 202:
                event_ids.append(response.json()["event"]["id"])
            if number % 10 == 0:
                client.get("/stats")
                client.get("/deliveries", params={"status": "failed"})
            if number % 25 == 0:
                client.post("/deliveries/retry-due", params={"force": True})
            if number % 30 == 0 and event_ids:
                client.post(f"/events/{rng.choice(event_ids)}/replay")
        print(f"sent {args.events} events, {len(event_ids)} accepted; stats: {client.get('/stats').json()}")


if __name__ == "__main__":
    main()
