from functools import wraps
from typing import Any, cast

from conansnap.model.graph import NodeContext
from conansnap.tracing.state import get_tracing_state


def _enter(conanfile: Any, phase: str) -> None:
    state = get_tracing_state()
    if state is None:
        return
    state.enter_phase(NodeContext.from_conanfile(conanfile), phase)
    method = getattr(conanfile, phase, None)
    if not callable(method) or getattr(method, "__conansnap_phase_wrapper__", False):
        return

    @wraps(method)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        try:
            return method(*args, **kwargs)
        finally:
            state.reset()

    cast(Any, wrapped).__conansnap_phase_wrapper__ = True
    setattr(conanfile, phase, wrapped)


def _reset() -> None:
    state = get_tracing_state()
    if state is not None:
        state.reset()


def pre_source(conanfile: Any) -> None:
    _enter(conanfile, "source")


def post_source(conanfile: Any) -> None:
    _reset()


def pre_generate(conanfile: Any) -> None:
    _enter(conanfile, "generate")


def post_generate(conanfile: Any) -> None:
    _reset()


def pre_build(conanfile: Any) -> None:
    _enter(conanfile, "build")


def post_build(conanfile: Any) -> None:
    _reset()


def post_build_fail(conanfile: Any) -> None:
    _reset()


def pre_package(conanfile: Any) -> None:
    _enter(conanfile, "package")


def post_package(conanfile: Any) -> None:
    _reset()
