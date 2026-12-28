import inspect
import os
import traceback
from collections.abc import Callable
from functools import wraps
from typing import Any, cast

from conansnap.diagnostics.actions import log_event
from conansnap.errors import ExportError
from conansnap.model.file_ops import FileOperation, validate_file_parameters
from conansnap.tracing.state import TraceState, get_tracing_state


def normalize_path(value: Any) -> str | None:
    if not isinstance(value, (str, os.PathLike)):
        return None
    try:
        path = os.fspath(value)
    except TypeError:
        return None
    if isinstance(path, bytes):
        return os.fsdecode(path)
    if isinstance(path, str):
        return path
    return None


def normalize_optional_path(value: Any) -> tuple[bool, str | None]:
    if value is None:
        return True, None
    path = normalize_path(value)
    if path is None:
        return False, None
    return True, path


def normalize_string_list(value: Any) -> list[str] | None:
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        if all(isinstance(item, str) for item in value):
            return list(value)
    return None


def normalize_excludes(value: Any) -> list[str] | None:
    if value is None:
        return []
    return normalize_string_list(value)


def unwrap_original(value: Any) -> Any:
    current = value
    while getattr(current, "__conansnap_patch__", False):
        original = getattr(current, "__conansnap_original__", None)
        if original is None or original is current:
            break
        current = original
    return current


def log_interception_error(
    state: TraceState,
    api: str,
    exc: BaseException,
) -> None:
    call_site = "unknown"
    for frame in reversed(traceback.extract_stack()):
        if "conansnap/tracing/" not in frame.filename.replace("\\", "/"):
            call_site = f"{frame.filename}:{frame.lineno}"
            break
    node = state.node
    phase = state.phase
    trace = "".join(
        traceback.format_exception(type(exc), exc, exc.__traceback__)
    ).rstrip()
    log_event(
        "TRACE_ERROR",
        f"Failed to intercept or record {api}: {type(exc).__name__}: {exc}\n"
        f"api={api} call_site={call_site}\nTraceback:\n{trace}",
        node=node.stable_id if node is not None else None,
        phase=phase,
    )


def record_file_operation(
    state: TraceState,
    api: str,
    cwd: str,
    parameters: dict[str, Any],
) -> None:
    if state.node is None or state.phase is None:
        exc = ExportError("Cannot record a file operation without active node and phase")
        log_interception_error(state, api, exc)
        raise exc
    try:
        validated = validate_file_parameters(api, parameters)
    except ValueError as exc:
        log_interception_error(state, api, exc)
        raise ExportError(f"Invalid traced file operation {api}: {exc}") from exc
    sequence, operation_id = state.recorder.next_operation_id()
    operation = FileOperation(
        operation_id=operation_id,
        sequence=sequence,
        node=state.node,
        phase=state.phase,
        cwd=cwd,
        api=api,
        parameters=validated,
    )
    try:
        with state.suspended():
            state.recorder.record(operation)
    except BaseException as exc:
        log_interception_error(state, api, exc)
        raise


def wrap_function(
    original: Callable[..., Any],
    api: str,
    build_parameters: Callable[[inspect.BoundArguments], dict[str, Any] | None],
) -> Callable[..., Any]:
    signature = inspect.signature(original)

    @wraps(original)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        state = get_tracing_state()
        if state is None or not state.begin_operation():
            return original(*args, **kwargs)
        try:
            cwd = os.path.abspath(os.getcwd())
            result = original(*args, **kwargs)
            try:
                bound = signature.bind(*args, **kwargs)
                bound.apply_defaults()
            except TypeError as exc:
                log_interception_error(state, api, exc)
                return result
            except BaseException as exc:
                log_interception_error(state, api, exc)
                raise
            try:
                parameters = build_parameters(bound)
            except BaseException as exc:
                log_interception_error(state, api, exc)
                raise
            if parameters is not None:
                record_file_operation(state, api, cwd, parameters)
            return result
        finally:
            state.end_operation()

    cast(Any, wrapped).__conansnap_patch__ = True
    cast(Any, wrapped).__conansnap_original__ = original
    return wrapped


def install_on_object(
    target: Any,
    attribute: str,
    api: str,
    build_parameters: Callable[[inspect.BoundArguments], dict[str, Any] | None],
) -> None:
    original = getattr(target, attribute)
    if getattr(original, "__conansnap_patch__", False):
        return
    setattr(target, attribute, wrap_function(original, api, build_parameters))
