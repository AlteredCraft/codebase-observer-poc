def test_registry_crud(client):
    source = client.post("/sources", json={"name": "stripe"})
    assert source.status_code == 201
    assert source.json()["secret"]
    assert [s["name"] for s in client.get("/sources").json()] == ["stripe"]

    endpoint = client.post("/endpoints", json={"name": "billing", "url": "https://ok.test/in"})
    assert endpoint.status_code == 201

    rule = client.post(
        "/rules",
        json={
            "source_id": source.json()["id"],
            "endpoint_id": endpoint.json()["id"],
            "event_pattern": "invoice.*",
        },
    )
    assert rule.status_code == 201
    assert len(client.get("/rules").json()) == 1
    assert client.delete(f"/rules/{rule.json()['id']}").status_code == 204
    assert client.get("/rules").json() == []


def test_rule_requires_existing_source_and_known_transform(client, wiring):
    source, endpoint, _ = wiring()
    missing = client.post(
        "/rules", json={"source_id": "nope", "endpoint_id": endpoint["id"], "event_pattern": "*"}
    )
    assert missing.status_code == 404
    unknown = client.post(
        "/rules",
        json={
            "source_id": source["id"],
            "endpoint_id": endpoint["id"],
            "event_pattern": "*",
            "transform": "explode",
        },
    )
    assert unknown.status_code == 422


def test_ingest_delivers_to_matching_rule(client, wiring, send_event):
    source, endpoint, rule = wiring(pattern="order.*")
    response = send_event(source, "order.created", {"id": 1, "total": 20})
    assert response.status_code == 202
    body = response.json()
    assert len(body["deliveries"]) == 1
    delivery = body["deliveries"][0]
    assert delivery["status"] == "delivered"
    assert delivery["endpoint_id"] == endpoint["id"]
    assert delivery["rule_id"] == rule["id"]
    assert client.get(f"/deliveries/{delivery['id']}").json()["attempts"] == 1


def test_ingest_skips_non_matching_rules(wiring, send_event):
    source, _, _ = wiring(pattern="order.*")
    response = send_event(source, "user.created", {"id": 1})
    assert response.status_code == 202
    assert response.json()["deliveries"] == []


def test_ingest_rejects_bad_signature_and_unknown_source(client, wiring, send_event):
    source, _, _ = wiring()
    assert send_event(source, "x", {"a": 1}, signature="bad").status_code == 401
    assert send_event({"id": "missing", "secret": "s"}, "x", {"a": 1}).status_code == 404


def test_ingest_rejects_non_object_payload(client, wiring):
    from relay.domain.signing import sign

    source, _, _ = wiring()
    body = b"[1, 2]"
    response = client.post(
        f"/ingest/{source['id']}",
        content=body,
        headers={"X-Event-Type": "x", "X-Signature": sign(source["secret"], body)},
    )
    assert response.status_code == 422


def test_transform_is_applied_before_delivery(client, wiring, send_event):
    source, _, _ = wiring(transform="pick", config={"fields": ["id"]})
    delivery = send_event(source, "a", {"id": 5, "secret": "x"}).json()["deliveries"][0]
    assert client.get(f"/deliveries/{delivery['id']}").json()["sent_payload"] == {"id": 5}


def test_failed_delivery_is_retried_until_dead(client, wiring, send_event):
    source, _, _ = wiring(host="down.test")
    delivery = send_event(source, "a", {"id": 1}).json()["deliveries"][0]
    assert delivery["status"] == "failed"
    assert delivery["last_error"]

    for _ in range(5):
        client.post("/deliveries/retry-due", params={"force": True})
    final = client.get(f"/deliveries/{delivery['id']}").json()
    assert final["status"] == "dead"
    assert final["attempts"] == 4


def test_replay_creates_new_deliveries(client, wiring, send_event):
    source, _, _ = wiring()
    event_id = send_event(source, "a", {"id": 1}).json()["event"]["id"]
    replay = client.post(f"/events/{event_id}/replay")
    assert replay.status_code == 202
    assert len(replay.json()["deliveries"]) == 1
    assert len(client.get("/deliveries").json()) == 2
    assert client.post("/events/missing/replay").status_code == 404


def test_stats_counts_by_status(client, wiring, send_event):
    ok_source, _, _ = wiring()
    down_source, _, _ = wiring(host="down.test")
    send_event(ok_source, "a", {"id": 1})
    send_event(down_source, "a", {"id": 2})
    stats = client.get("/stats").json()
    assert stats["events"] == 2
    assert stats["deliveries"] == {"delivered": 1, "failed": 1}
    assert client.get("/deliveries", params={"status": "failed"}).json()[0]["status"] == "failed"
