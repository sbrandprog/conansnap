from pathlib import Path

from conansnap.model.graph import NodeContext
from conansnap.tracing.recorder import TraceRecorder
from conansnap.tracing.state import TraceState


def node() -> NodeContext:
    return NodeContext(
        reference="pkg/1.0",
        package_id="package-id",
        context="host",
        recipe_folder=None,
        source_folder=None,
        build_folder=None,
        generators_folder=None,
        package_folder=None,
    )


def test_operation_capture_is_limited_to_active_top_level_phase(tmp_path: Path) -> None:
    state = TraceState(TraceRecorder(tmp_path / "trace.jsonl"))

    assert state.begin_operation() is False

    state.enter_phase(node(), "generate")
    assert state.begin_operation() is False

    state.enter_phase(node(), "build")
    assert state.begin_operation() is True
    assert state.begin_operation() is False
    state.end_operation()

    with state.suspended():
        assert state.begin_operation() is False
    assert state.begin_operation() is True
    state.end_operation()

    state.reset()
    assert state.begin_operation() is False
