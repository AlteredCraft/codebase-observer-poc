from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from todo.api.app import create_app
from todo.bootstrap import build_container


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    container = build_container(db_path=tmp_path / "todo.db", seed=7, sleep=lambda _s: None)
    return TestClient(create_app(container))


@pytest.fixture
def new_list(client: TestClient):
    def _new(name: str = "Home") -> dict:
        return client.post("/lists", json={"name": name}).json()

    return _new


@pytest.fixture
def add(client: TestClient):
    def _add(todo_list: dict, title: str, due_in: int | None = None, **fields) -> dict:
        if due_in is not None:
            fields["due_on"] = (date.today() + timedelta(days=due_in)).isoformat()
        response = client.post(f"/lists/{todo_list['id']}/todos", json={"title": title, **fields})
        assert response.status_code == 201, response.text
        return response.json()

    return _add
