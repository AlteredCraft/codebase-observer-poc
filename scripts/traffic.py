"""Sends a mix of requests to a running todo app so the live overlay has data.

    uv run python scripts/traffic.py --todos 150
"""

import argparse
import random
from datetime import date, timedelta

import httpx

LISTS = ["Home", "Work", "Errands"]
TITLES = ["Buy milk", "Call the dentist", "Send the invoice", "Water the plants", "Book flights",
          "Take out the bins", "Review the budget", "Renew the passport"]
PRIORITIES = ["low", "normal", "normal", "high"]
VIEWS = ["all", "today", "overdue", "upcoming", "done"]
CHANNELS = ["email", "push", "sms", "pager"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--todos", type=int, default=150)
    parser.add_argument("--seed", type=int, default=3)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    today = date.today()

    with httpx.Client(base_url=args.base_url, timeout=30) as client:
        lists = [client.post("/lists", json={"name": name}).json() for name in LISTS]
        client.post("/lists", json={"name": LISTS[0]})

        open_ids: list[str] = []
        done_ids: list[str] = []
        for number in range(args.todos):
            todo_list = rng.choice(lists)
            roll = rng.random()
            due_on = None if roll < 0.3 else (today + timedelta(days=rng.randint(-3, 6))).isoformat()
            body = {
                "title": "   " if 0.3 <= roll < 0.33 else rng.choice(TITLES),
                "priority": rng.choice(PRIORITIES),
                "due_on": due_on,
                "repeat": rng.choice(["daily", "weekly"]) if roll > 0.8 else "never",
            }
            list_id = "unknown" if 0.33 <= roll < 0.36 else todo_list["id"]
            response = client.post(f"/lists/{list_id}/todos", json=body)
            if response.status_code == 201:
                open_ids.append(response.json()["id"])

            if number % 2 == 0:
                client.get(f"/lists/{todo_list['id']}/todos", params={"view": rng.choice(VIEWS)})
            if number % 3 == 0 and open_ids:
                todo_id = open_ids.pop(rng.randrange(len(open_ids)))
                completed = client.post(f"/todos/{todo_id}/complete").json()
                done_ids.append(todo_id)
                if completed["next"]:
                    open_ids.append(completed["next"]["id"])
            if number % 7 == 0 and done_ids:
                client.post(f"/todos/{rng.choice(done_ids)}/complete")
            if number % 9 == 0 and open_ids:
                client.put(
                    f"/todos/{rng.choice(open_ids)}",
                    json={"title": rng.choice(TITLES), "priority": "high", "due_on": today.isoformat()},
                )
            if number % 10 == 0:
                client.get("/stats")
                client.get("/reminders", params={"status": "failed"})
                client.get(f"/lists/{todo_list['id']}/todos", params={"view": "someday"})
            if number % 12 == 0 and done_ids:
                todo_id = done_ids.pop(rng.randrange(len(done_ids)))
                if client.post(f"/todos/{todo_id}/reopen").status_code == 200:
                    open_ids.append(todo_id)
            if number % 15 == 0:
                client.get("/todos/unknown")
            if number % 20 == 0 and open_ids:
                client.delete(f"/todos/{open_ids.pop(rng.randrange(len(open_ids)))}")
            if number % 25 == 0:
                client.post("/reminders/send", params={"channel": CHANNELS[number // 25 % len(CHANNELS)]})
            if number % 40 == 0:
                client.post(f"/lists/{todo_list['id']}/todos/clear-completed")
        print(f"added {args.todos} todos; stats: {client.get('/stats').json()}")


if __name__ == "__main__":
    main()
