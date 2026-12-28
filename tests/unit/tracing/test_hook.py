import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from conansnap.capture.generated import write_generated_capture_rules
from conansnap.capture.staging import CaptureStaging
from conansnap.tracing.hook import (
    post_build,
    post_package,
    pre_build,
    pre_package,
)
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


class BuildRecipe:
    display_name = "pkg/1.0"
    _conan_node = None
    recipe_folder = None
    source_folder = None
    package_folder = None

    def __init__(self, build: Path, generators: Path) -> None:
        self.build_folder = str(build)
        self.generators_folder = str(generators)

    def build(self) -> None:
        pass


class PackageOnlyRecipe:
    display_name = "pkg/1.0"
    _conan_node = None
    recipe_folder = None
    source_folder = None
    package_folder = None

    def __init__(self, build: Path, generators: Path) -> None:
        self.build_folder = str(build)
        self.generators_folder = str(generators)

    def package(self) -> None:
        pass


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


def test_post_build_captures_additional_generated_and_freezes_copy(
    tmp_path: Path,
) -> None:
    staging_root = tmp_path / "staging"
    staging = CaptureStaging(staging_root)
    write_generated_capture_rules(
        staging_root,
        [SimpleNamespace(glob="**/*.capture", target_name=None, required=True)],
    )
    build = tmp_path / "build"
    generators = tmp_path / "generators"
    build.mkdir()
    generators.mkdir()
    captured = build / "state.capture"
    captured.write_text("before-package", encoding="utf-8")
    state = TraceState(TraceRecorder(tmp_path / "trace.jsonl"), capture=staging)
    configure_tracing(state)
    recipe = BuildRecipe(build, generators)
    try:
        post_build(recipe)
        captured.write_text("after-package", encoding="utf-8")
        post_package(recipe)
    finally:
        clear_tracing()

    records = [
        json.loads(line)
        for line in (staging_root / "additional_generated.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line
    ]
    assert len(records) == 1
    assert records[0]["source_role"] == "build"
    staged = staging_root / records[0]["staging_file"]
    assert staged.read_text(encoding="utf-8") == "before-package"


def test_post_package_captures_additional_generated_for_package_only_node(
    tmp_path: Path,
) -> None:
    staging_root = tmp_path / "staging"
    staging = CaptureStaging(staging_root)
    write_generated_capture_rules(
        staging_root,
        [SimpleNamespace(glob="**/*.capture", target_name=None, required=True)],
    )
    build = tmp_path / "build"
    generators = tmp_path / "generators"
    build.mkdir()
    generators.mkdir()
    (build / "package.capture").write_text("packaged", encoding="utf-8")
    state = TraceState(TraceRecorder(tmp_path / "trace.jsonl"), capture=staging)
    configure_tracing(state)
    recipe = PackageOnlyRecipe(build, generators)
    try:
        post_build(recipe)
        assert (staging_root / "additional_generated.jsonl").read_text(encoding="utf-8") == ""
        post_package(recipe)
    finally:
        clear_tracing()

    records = [
        json.loads(line)
        for line in (staging_root / "additional_generated.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line
    ]
    assert len(records) == 1
    assert records[0]["destination"] == "package.capture"
