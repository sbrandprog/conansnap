from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from conansnap.capture.staging import CaptureStaging
from conansnap.model.graph import NodeContext
from conansnap.tracing.recorder import TraceRecorder


@dataclass
class TraceState:
    recorder: TraceRecorder
    capture: CaptureStaging | None = None
    main_project_root: str | None = None
    node: NodeContext | None = None
    phase: str | None = None
    operation_depth: int = 0
    suppression_depth: int = 0

    def enter_phase(self, node: NodeContext, phase: str) -> None:
        self.node = node
        self.phase = phase
        self.operation_depth = 0
        self.suppression_depth = 0

    def reset(self) -> None:
        self.node = None
        self.phase = None
        self.operation_depth = 0
        self.suppression_depth = 0

    def begin_operation(self) -> bool:
        if (
            self.node is None
            or self.phase not in {"build", "package"}
            or self.operation_depth != 0
            or self.suppression_depth != 0
        ):
            return False
        self.operation_depth = 1
        return True

    def end_operation(self) -> None:
        self.operation_depth = 0

    @contextmanager
    def suspended(self) -> Iterator[None]:
        self.suppression_depth += 1
        try:
            yield
        finally:
            self.suppression_depth -= 1


_current_state: TraceState | None = None


def configure_tracing(state: TraceState) -> None:
    global _current_state
    _current_state = state


def get_tracing_state() -> TraceState | None:
    return _current_state


def clear_tracing() -> None:
    global _current_state
    if _current_state is not None:
        _current_state.reset()
    _current_state = None
