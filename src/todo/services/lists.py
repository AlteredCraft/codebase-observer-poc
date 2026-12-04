from todo.domain.errors import Conflict, NotFound
from todo.domain.models import TodoList
from todo.domain.ports import IdGenerator, ListRepo, TodoRepo
from todo.domain.titles import clean_title
from todo.telemetry import traced


class ListService:
    def __init__(self, lists: ListRepo, todos: TodoRepo, ids: IdGenerator) -> None:
        self._lists = lists
        self._todos = todos
        self._ids = ids

    @traced
    def create_list(self, name: str) -> TodoList:
        name = clean_title(name)
        if self._lists.find_by_name(name) is not None:
            raise Conflict(f"a list named {name!r} already exists")
        todo_list = TodoList(id=self._ids.new_id(), name=name)
        self._lists.add(todo_list)
        return todo_list

    def all_lists(self) -> list[TodoList]:
        return self._lists.all()

    def require_list(self, list_id: str) -> TodoList:
        todo_list = self._lists.get(list_id)
        if todo_list is None:
            raise NotFound("list", list_id)
        return todo_list

    @traced
    def delete_list(self, list_id: str) -> None:
        self.require_list(list_id)
        self._todos.delete_in_list(list_id)
        self._lists.delete(list_id)
