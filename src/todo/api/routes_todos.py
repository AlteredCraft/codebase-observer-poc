from dataclasses import asdict

from fastapi import APIRouter, Response

from todo.api.deps import ServicesDep
from todo.api.schemas import ClearedOut, CompletionOut, ErrorOut, TodoEdit, TodoIn, TodoOut
from todo.services.todos import Completion

in_list = APIRouter(prefix="/lists/{list_id}/todos", tags=["todos"])
todos = APIRouter(prefix="/todos", tags=["todos"])

NOT_FOUND = {404: {"model": ErrorOut}}
NOT_FOUND_OR_CONFLICT = {404: {"model": ErrorOut}, 409: {"model": ErrorOut}}


def to_completion_out(result: Completion) -> CompletionOut:
    return CompletionOut(
        todo=TodoOut(**asdict(result.todo)),
        next=TodoOut(**asdict(result.next)) if result.next else None,
    )


@in_list.post("", status_code=201, responses=NOT_FOUND)
def add_todo(list_id: str, body: TodoIn, services: ServicesDep) -> TodoOut:
    todo = services.todos.add(list_id, body.title, body.priority, body.due_on, body.repeat)
    return TodoOut(**asdict(todo))


@in_list.get("", responses=NOT_FOUND)
def list_todos(list_id: str, services: ServicesDep, view: str = "all") -> list[TodoOut]:
    return [TodoOut(**asdict(todo)) for todo in services.todos.find(list_id, view)]


@in_list.post("/clear-completed", responses=NOT_FOUND)
def clear_completed(list_id: str, services: ServicesDep) -> ClearedOut:
    return ClearedOut(removed=services.todos.clear_completed(list_id))


@todos.get("/{todo_id}", responses=NOT_FOUND)
def get_todo(todo_id: str, services: ServicesDep) -> TodoOut:
    return TodoOut(**asdict(services.todos.get(todo_id)))


@todos.put("/{todo_id}", responses=NOT_FOUND)
def edit_todo(todo_id: str, body: TodoEdit, services: ServicesDep) -> TodoOut:
    todo = services.todos.edit(todo_id, body.title, body.priority, body.due_on)
    return TodoOut(**asdict(todo))


@todos.delete("/{todo_id}", status_code=204, responses=NOT_FOUND)
def delete_todo(todo_id: str, services: ServicesDep) -> Response:
    services.todos.delete(todo_id)
    return Response(status_code=204)


@todos.post("/{todo_id}/complete", responses=NOT_FOUND_OR_CONFLICT)
def complete_todo(todo_id: str, services: ServicesDep) -> CompletionOut:
    return to_completion_out(services.todos.complete(todo_id))


@todos.post("/{todo_id}/reopen", responses=NOT_FOUND_OR_CONFLICT)
def reopen_todo(todo_id: str, services: ServicesDep) -> TodoOut:
    return TodoOut(**asdict(services.todos.reopen(todo_id)))
