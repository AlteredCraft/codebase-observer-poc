import functools
import inspect
from collections.abc import Callable
from typing import Any

from opentelemetry import trace

CODE_FUNCTION_NAME = "code.function.name"
CODE_FILE_PATH = "code.file.path"
CODE_LINE_NUMBER = "code.line.number"


def code_attributes(func: Callable[..., Any]) -> dict[str, str | int]:
    """OTel code.* attributes; code.function.name is the fully qualified name."""
    target = inspect.unwrap(func)
    attributes: dict[str, str | int] = {
        CODE_FUNCTION_NAME: f"{target.__module__}.{target.__qualname__}"
    }
    code = getattr(target, "__code__", None)
    if code is not None:
        attributes[CODE_FILE_PATH] = code.co_filename
        attributes[CODE_LINE_NUMBER] = code.co_firstlineno
    return attributes


def traced[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    attributes = code_attributes(func)
    name = ".".join(str(attributes[CODE_FUNCTION_NAME]).split(".")[-2:])

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        tracer = trace.get_tracer("relay")
        with tracer.start_as_current_span(name, attributes=attributes):
            return func(*args, **kwargs)

    return wrapper
