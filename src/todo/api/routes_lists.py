from dataclasses import asdict

from fastapi import APIRouter, Response

from todo.api.deps import ServicesDep
from todo.api.schemas import ErrorOut, ListIn, ListOut

lists = APIRouter(prefix="/lists", tags=["lists"])


@lists.post("", status_code=201, responses={409: {"model": ErrorOut}})
def create_list(body: ListIn, services: ServicesDep) -> ListOut:
    return ListOut(**asdict(services.lists.create_list(body.name)))


@lists.get("")
def all_lists(services: ServicesDep) -> list[ListOut]:
    return [ListOut(**asdict(todo_list)) for todo_list in services.lists.all_lists()]


@lists.delete("/{list_id}", status_code=204, responses={404: {"model": ErrorOut}})
def delete_list(list_id: str, services: ServicesDep) -> Response:
    services.lists.delete_list(list_id)
    return Response(status_code=204)
