from typing import Annotated

from fastapi import APIRouter, Depends, Request

router = APIRouter(prefix="/counters")


def current_rule(rule: str = "double") -> str:
    return rule


@router.post("/{key}")
def bump(key: str, request: Request, rule: Annotated[str, Depends(current_rule)]) -> dict[str, int]:
    return {"value": request.app.state.counter.bump(key, rule)}


@router.get("/{key}/fail")
def fail(key: str, request: Request) -> dict[str, int]:
    return {"value": request.app.state.counter.fail(key)}
