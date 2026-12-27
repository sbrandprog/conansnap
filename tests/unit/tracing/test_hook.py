from pathlib import Path
from typing import Any

import pytest

from conansnap.tracing.hook import post_build, pre_build, pre_package
from conansnap.tracing.recorder import TraceRecorder
from conansnap.tracing.state import TraceState, clear_tracing, configure_tracing


class FailingRecipe:
    display_name = "pkg/1.0"
    _conan_node = None
    recipe_folder = None
    source_folder = None
    build_folder = None
    generators_folder = None
    package_folder = None

    def build(self) -> None:
        raise RuntimeError("build failed")

    def package(self) -> None:
        raise RuntimeError("package failed")


@pytest.mark.parametrize(("enter", "phase"), [(pre_build, "build"), (pre_package, "package")])
def test_phase_wrapper_resets_state_without_fail_hook(
    tmp_path: Path, enter: Any, phase: str
) -> None:
    state = TraceState(TraceRecorder(tmp_path / "trace.jsonl"))
    configure_tracing(state)
    recipe = FailingRecipe()
    try:
        enter(recipe)
        assert state.phase == phase
        with pytest.raises(RuntimeError, match=f"{phase} failed"):
            getattr(recipe, phase)()
        assert state.phase is None
        assert state.node is None
    finally:
        clear_tracing()


def test_post_build_reset_is_safe_after_method_wrapper(tmp_path: Path) -> None:
    state = TraceState(TraceRecorder(tmp_path / "trace.jsonl"))
    configure_tracing(state)
    recipe = FailingRecipe()
    try:
        pre_build(recipe)
        with pytest.raises(RuntimeError):
            recipe.build()
        post_build(recipe)
        assert state.phase is None
    finally:
        clear_tracing()
