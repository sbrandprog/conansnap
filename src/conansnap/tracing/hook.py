from functools import wraps
from pathlib import Path
from typing import Any, cast

from conansnap.errors import ExportError
from conansnap.model.graph import NodeContext
from conansnap.tracing.state import get_tracing_state


def _validate_main_source(node: NodeContext) -> None:
    state = get_tracing_state()
    if (
        state is None
        or not node.consumer
        or state.main_source_root is None
        or node.source_folder is None
    ):
        return
    expected = Path(state.main_source_root).resolve(strict=False)
    actual = Path(node.source_folder).resolve(strict=False)
    if actual != expected:
        raise ExportError(
            f"Main project source root mismatch: configured {expected}, actual {actual}"
        )


def _enter(conanfile: Any, phase: str) -> None:
    state = get_tracing_state()
    if state is None:
        return
    node = NodeContext.from_conanfile(conanfile)
    _validate_main_source(node)
    if state.capture is not None:
        with state.suspended():
            state.capture.record_phase(node, phase)
    state.enter_phase(node, phase)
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


def _capture_source(conanfile: Any) -> None:
    state = get_tracing_state()
    if state is not None and state.capture is not None:
        with state.suspended():
            state.capture.capture_source(NodeContext.from_conanfile(conanfile))


def _capture_generated(conanfile: Any) -> None:
    state = get_tracing_state()
    if state is not None and state.capture is not None:
        with state.suspended():
            state.capture.capture_generated(NodeContext.from_conanfile(conanfile))


def _capture_additional_generated(conanfile: Any) -> None:
    state = get_tracing_state()
    if state is not None and state.capture is not None:
        with state.suspended():
            state.capture.capture_additional_generated(
                NodeContext.from_conanfile(conanfile)
            )


def _capture_dependency_aliases(conanfile: Any) -> None:
    state = get_tracing_state()
    if state is None or state.capture is None:
        return
    dependencies = getattr(conanfile, "dependencies", None)
    if dependencies is None:
        return
    try:
        values = list(dependencies.values())
    except Exception:
        return
    with state.suspended():
        for dependency in values:
            folder = getattr(dependency, "package_folder", None)
            if folder is None:
                continue
            raw = getattr(dependency, "_conanfile", dependency)
            node = NodeContext.from_conanfile(raw)
            state.capture.record_package_alias(node, str(folder))


def pre_source(conanfile: Any) -> None:
    _enter(conanfile, "source")


def post_source(conanfile: Any) -> None:
    _reset()
    _capture_source(conanfile)


def pre_generate(conanfile: Any) -> None:
    _capture_source(conanfile)
    _capture_dependency_aliases(conanfile)
    _enter(conanfile, "generate")


def post_generate(conanfile: Any) -> None:
    _reset()
    _capture_generated(conanfile)


def pre_build(conanfile: Any) -> None:
    _capture_source(conanfile)
    _capture_dependency_aliases(conanfile)
    _enter(conanfile, "build")


def post_build(conanfile: Any) -> None:
    try:
        if callable(getattr(conanfile, "build", None)):
            _capture_additional_generated(conanfile)
    finally:
        _reset()


def post_build_fail(conanfile: Any) -> None:
    _reset()


def pre_package(conanfile: Any) -> None:
    _capture_source(conanfile)
    _enter(conanfile, "package")


def post_package(conanfile: Any) -> None:
    try:
        if not callable(getattr(conanfile, "build", None)):
            _capture_additional_generated(conanfile)
    finally:
        _reset()
