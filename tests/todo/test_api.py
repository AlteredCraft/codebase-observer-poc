def titles(response) -> list[str]:
    return [todo["title"] for todo in response.json()]


def test_list_crud(client):
    created = client.post("/lists", json={"name": "  Home "})
    assert created.status_code == 201
    assert created.json()["name"] == "Home"
    assert client.post("/lists", json={"name": "Home"}).status_code == 409
    assert client.post("/lists", json={"name": "   "}).status_code == 422
    assert [item["name"] for item in client.get("/lists").json()] == ["Home"]

    list_id = created.json()["id"]
    assert client.delete(f"/lists/{list_id}").status_code == 204
    assert client.delete(f"/lists/{list_id}").status_code == 404
    assert client.get("/lists").json() == []


def test_add_todo_needs_a_list_a_title_and_a_date_to_repeat(client, new_list):
    home = new_list()
    assert client.post("/lists/nope/todos", json={"title": "x"}).status_code == 404
    assert client.post(f"/lists/{home['id']}/todos", json={"title": "   "}).status_code == 422
    repeating = client.post(f"/lists/{home['id']}/todos", json={"title": "x", "repeat": "daily"})
    assert repeating.status_code == 422

    todo = client.post(f"/lists/{home['id']}/todos", json={"title": " Buy   milk "}).json()
    assert todo["title"] == "Buy milk"
    assert todo["done"] is False
    assert todo["priority"] == "normal"
    assert client.get(f"/todos/{todo['id']}").json() == todo
    assert client.get("/todos/nope").status_code == 404


def test_todos_come_back_open_first_by_priority_then_due_date(client, new_list, add):
    home = new_list()
    add(home, "undated")
    add(home, "later", due_in=5)
    add(home, "sooner", due_in=1)
    add(home, "urgent", due_in=9, priority="high")
    finished = add(home, "finished", priority="high")
    client.post(f"/todos/{finished['id']}/complete")
    listed = client.get(f"/lists/{home['id']}/todos")
    assert titles(listed) == ["urgent", "sooner", "later", "undated", "finished"]
    assert client.get("/lists/nope/todos").status_code == 404


def test_views_filter_by_due_date(client, new_list, add):
    home = new_list()
    add(home, "late", due_in=-2)
    add(home, "now", due_in=0)
    add(home, "soon", due_in=3)
    finished = add(home, "finished", due_in=0)
    client.post(f"/todos/{finished['id']}/complete")

    def view(name: str):
        return client.get(f"/lists/{home['id']}/todos", params={"view": name})

    assert titles(view("today")) == ["now"]
    assert titles(view("overdue")) == ["late"]
    assert titles(view("upcoming")) == ["soon"]
    assert titles(view("done")) == ["finished"]
    assert len(view("all").json()) == 4
    assert view("someday").status_code == 422


def test_edit_replaces_title_priority_and_due_date(client, new_list, add):
    todo = add(new_list(), "Call mum", due_in=2)
    edited = client.put(f"/todos/{todo['id']}", json={"title": "Call  dad", "priority": "high"})
    assert edited.status_code == 200
    assert edited.json()["title"] == "Call dad"
    assert edited.json()["priority"] == "high"
    assert edited.json()["due_on"] is None
    assert client.put(f"/todos/{todo['id']}", json={"title": " "}).status_code == 422
    assert client.put("/todos/nope", json={"title": "x"}).status_code == 404


def test_complete_and_reopen(client, new_list, add):
    todo = add(new_list(), "Water plants")
    completed = client.post(f"/todos/{todo['id']}/complete")
    assert completed.status_code == 200
    assert completed.json()["todo"]["done"] is True
    assert completed.json()["todo"]["completed_at"] is not None
    assert completed.json()["next"] is None
    assert client.post(f"/todos/{todo['id']}/complete").status_code == 409

    reopened = client.post(f"/todos/{todo['id']}/reopen")
    assert reopened.json()["done"] is False
    assert reopened.json()["completed_at"] is None
    assert client.post(f"/todos/{todo['id']}/reopen").status_code == 409
    assert client.post("/todos/nope/complete").status_code == 404


def test_completing_a_repeating_todo_schedules_the_next_one(client, new_list, add):
    home = new_list()
    todo = add(home, "Take out bins", due_in=0, repeat="weekly", priority="high")
    result = client.post(f"/todos/{todo['id']}/complete").json()
    following = result["next"]
    assert following["id"] != todo["id"]
    assert following["title"] == "Take out bins"
    assert following["priority"] == "high"
    assert following["repeat"] == "weekly"
    assert following["done"] is False
    assert titles(client.get(f"/lists/{home['id']}/todos", params={"view": "upcoming"})) == [
        "Take out bins"
    ]


def test_delete_todo_and_clear_completed(client, new_list, add):
    home = new_list()
    keep, drop, finished = add(home, "keep"), add(home, "drop"), add(home, "finished")
    assert client.delete(f"/todos/{drop['id']}").status_code == 204
    assert client.delete(f"/todos/{drop['id']}").status_code == 404
    client.post(f"/todos/{finished['id']}/complete")
    cleared = client.post(f"/lists/{home['id']}/todos/clear-completed")
    assert cleared.json() == {"removed": 1}
    assert [t["id"] for t in client.get(f"/lists/{home['id']}/todos").json()] == [keep["id"]]


def test_deleting_a_list_removes_its_todos(client, new_list, add):
    home = new_list()
    todo = add(home, "orphan")
    client.delete(f"/lists/{home['id']}")
    assert client.get(f"/todos/{todo['id']}").status_code == 404


def test_reminders_go_to_open_todos_that_are_due(client, new_list, add):
    home = new_list()
    late, now = add(home, "late", due_in=-1), add(home, "now", due_in=0)
    add(home, "soon", due_in=2)
    add(home, "undated")
    finished = add(home, "finished", due_in=0)
    client.post(f"/todos/{finished['id']}/complete")

    sent = client.post("/reminders/send")
    assert sent.status_code == 200
    assert {r["todo_id"] for r in sent.json()} == {late["id"], now["id"]}
    assert {(r["channel"], r["status"], r["error"]) for r in sent.json()} == {("email", "sent", None)}
    assert len(client.get("/reminders").json()) == 2


def test_reminder_failures_are_recorded(client, new_list, add):
    home = new_list()
    for number in range(12):
        add(home, f"task {number}", due_in=0)

    paged = client.post("/reminders/send", params={"channel": "pager"}).json()
    assert {r["status"] for r in paged} == {"failed"}
    assert all("pager" in r["error"] for r in paged)

    texted = client.post("/reminders/send", params={"channel": "sms"}).json()
    assert {r["status"] for r in texted} == {"sent", "failed"}

    pushed = client.post("/reminders/send", params={"channel": "push"}).json()
    assert {r["status"] for r in pushed} == {"sent"}

    failed = client.get("/reminders", params={"status": "failed"}).json()
    assert len(failed) == 12 + sum(r["status"] == "failed" for r in texted)


def test_stats_count_todos_and_reminders(client, new_list, add):
    home = new_list()
    add(home, "late", due_in=-1)
    add(home, "soon", due_in=4)
    finished = add(home, "finished")
    client.post(f"/todos/{finished['id']}/complete")
    client.post("/reminders/send")
    assert client.get("/stats").json() == {
        "open": 2, "done": 1, "overdue": 1, "reminders": {"sent": 1},
    }
