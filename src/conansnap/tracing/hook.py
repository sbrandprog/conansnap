from functools import wraps
from pathlib import Path
from typing import Any, cast

from conansnap.diagnostics.actions import get_action_log, log_event
from conansnap.errors import ExportError
from conansnap.model.graph import NodeContext
from conansnap.tracing.state import get_tracing_state


def _validate_main_source(node: NodeContext) -> None:
    state = get_tracing_state()
    if (
        state is None
        or not node.consumer
        or state.main_project_root is None
        or node.source_folder is None
    ):
        return
    main_project_root = Path(state.main_project_root).resolve(strict=False)
    actual = Path(node.source_folder).resolve(strict=False)
    try:
        actual.relative_to(main_project_root)
    except ValueError as exc:
        raise ExportError(
            f"Main project source root {actual} is outside project root {main_project_root}"
        ) from exc


def _enter(conanfile: Any, phase: str) -> None:
    state = get_tracing_state()
    if state is None:
        return
    node = NodeContext.from_conanfile(conanfile)
    _validate_main_source(node)
    log_event(
        "PHASE",
        f"Entering phase {phase} for {node.reference}",
        node=node.stable_id,
        phase=phase,
    )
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
        except BaseException as exc:
            get_action_log().log_exception(
                exc,
                node=node.stable_id,
                phase=phase,
            )
            log_event(
                "PHASE_ERROR",
                f"Phase {phase} failed for {node.reference}: "
                f"{type(exc).__name__}: {exc}",
                node=node.stable_id,
                phase=phase,
            )
            raise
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
        node = NodeContext.from_conanfile(conanfile)
        _validate_main_source(node)
        log_event(
            "STAGING",
            f"Capturing frozen source for {node.reference}",
            node=node.stable_id,
        )
        try:
            with state.suspended():
                state.capture.capture_source(node)
        except BaseException as exc:
            get_action_log().log_exception(
                exc,
                node=node.stable_id,
                phase="source",
            )
            raise


def _capture_generated(conanfile: Any) -> None:
    state = get_tracing_state()
    if state is not None and state.capture is not None:
        node = NodeContext.from_conanfile(conanfile)
        log_event(
            "STAGING",
            f"Capturing generated templates for {node.reference}",
            node=node.stable_id,
        )
        try:
            with state.suspended():
                state.capture.capture_generated(node)
        except BaseException as exc:
            get_action_log().log_exception(
                exc,
                node=node.stable_id,
                phase="generate",
            )
            raise


def _capture_additional_generated(conanfile: Any, phase: str) -> None:
    state = get_tracing_state()
    if state is not None and state.capture is not None:
        node = NodeContext.from_conanfile(conanfile)
        log_event(
            "GENERATED",
            f"Capturing additional generated templates for {node.reference}",
            node=node.stable_id,
            phase=phase,
        )
        try:
            with state.suspended():
                state.capture.capture_additional_generated(node)
        except BaseException as exc:
            get_action_log().log_exception(
                exc,
                node=node.stable_id,
                phase=phase,
            )
            raise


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
    node = NodeContext.from_conanfile(conanfile)
    log_event(
        "PHASE",
        f"Completed phase source for {node.reference}",
        node=node.stable_id,
        phase="source",
    )
    _reset()
    _capture_source(conanfile)


def pre_generate(conanfile: Any) -> None:
    _capture_source(conanfile)
    _capture_dependency_aliases(conanfile)
    _enter(conanfile, "generate")


def post_generate(conanfile: Any) -> None:
    node = NodeContext.from_conanfile(conanfile)
    log_event(
        "PHASE",
        f"Completed phase generate for {node.reference}",
        node=node.stable_id,
        phase="generate",
    )
    _reset()
    _capture_generated(conanfile)


def pre_build(conanfile: Any) -> None:
    _capture_source(conanfile)
    _capture_dependency_aliases(conanfile)
    _enter(conanfile, "build")


def post_build(conanfile: Any) -> None:
    node = NodeContext.from_conanfile(conanfile)
    log_event(
        "PHASE",
        f"Completed phase build for {node.reference}",
        node=node.stable_id,
        phase="build",
    )
    try:
        if callable(getattr(conanfile, "build", None)):
            _capture_additional_generated(conanfile, "build")
    finally:
        _reset()


def post_build_fail(conanfile: Any) -> None:
    node = NodeContext.from_conanfile(conanfile)
    log_event(
        "PHASE",
        f"Failed phase build for {node.reference}",
        node=node.stable_id,
        phase="build",
    )
    _reset()


def pre_package(conanfile: Any) -> None:
    _capture_source(conanfile)
    _enter(conanfile, "package")


def post_package(conanfile: Any) -> None:
    node = NodeContext.from_conanfile(conanfile)
    log_event(
        "PHASE",
        f"Completed phase package for {node.reference}",
        node=node.stable_id,
        phase="package",
    )
    try:
        if not callable(getattr(conanfile, "build", None)):
            _capture_additional_generated(conanfile, "package")
    finally:
        _reset()
