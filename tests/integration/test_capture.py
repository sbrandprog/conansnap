import json
from pathlib import Path
from typing import Any

import pytest

from conansnap.capture.build import capture_project
from conansnap.conan.commands import ConanCommandResult, ConanCommandRunner
from conansnap.conan.home import conan_home_session
from conansnap.config.loader import load_config
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform
from conansnap.replay.planner import build_replay_plan

pytestmark = pytest.mark.integration

RECIPE = """from conan import ConanFile


class CaptureRecipe(ConanFile):
    name = "captureprobe"
    version = "0.1"
    settings = "os", "arch", "compiler", "build_type"
    generators = "CMakeToolchain", "CMakeDeps"

    def build(self):
        self.run(
            "/usr/bin/printf changed > source-marker.txt",
            cwd=self.source_folder,
            env=None,
        )
        self.run("/usr/bin/printf built > build-marker.txt", env=None)
"""

PROFILE = """[settings]
os=Linux
arch=x86_64
compiler=gcc
compiler.version=13
compiler.libcxx=libstdc++11
compiler.cppstd=17
build_type=Release
"""


class RecordingRunner(ConanCommandRunner):
    def __init__(self) -> None:
        super().__init__()
        self.metadata_calls: list[list[str]] = []
        self.build_calls: list[list[str]] = []
        self.cleanup_calls: list[list[str]] = []

    def run(self, arguments: list[str], home: Path) -> ConanCommandResult:
        if arguments[:2] == ["cache", "clean"]:
            self.cleanup_calls.append(arguments)
        else:
            self.metadata_calls.append(arguments)
        return super().run(arguments, home)

    def run_capture(
        self,
        arguments: list[str],
        home: Path,
        staging_root: Path,
        main_source_root: Path,
    ) -> ConanCommandResult:
        self.build_calls.append(arguments)
        return super().run_capture(arguments, home, staging_root, main_source_root)


def prepare(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> tuple[Any, Any, RecordingRunner]:
    recipe_dir = tmp_path / "recipe"
    recipe_dir.mkdir()
    (recipe_dir / "conanfile.py").write_text(RECIPE, encoding="utf-8")
    (recipe_dir / "source-marker.txt").write_text("original", encoding="utf-8")
    profile = tmp_path / "config-source" / "profiles" / "default"
    profile.parent.mkdir(parents=True)
    profile.write_text(PROFILE, encoding="utf-8")
    (tmp_path / "conan.lock").write_text('{"version": "0.5"}\n', encoding="utf-8")
    export_data["project"] = {
        "recipe": "./recipe/conanfile.py",
        "source_root": "./recipe",
    }
    export_data["conan_home"] = {
        "path": "./isolated-home",
        "config_install": [{"source": "./config-source", "type": "dir"}],
    }
    loaded = load_config(make_config_file(export_data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    return loaded, layout, RecordingRunner()


def test_single_conan_build_creates_raw_capture(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded, layout, runner = prepare(export_data, make_config_file, tmp_path)

    with conan_home_session(loaded, layout, UnixPlatform(), runner=runner) as home:
        runner.metadata_calls.clear()
        capture = capture_project(loaded, layout, UnixPlatform(), home)

    assert len(runner.build_calls) == 1
    assert runner.build_calls[0][0] == "build"
    assert "--build=*" in runner.build_calls[0]
    assert "--lockfile-out" in runner.build_calls[0]
    assert len(runner.metadata_calls) == 2
    assert runner.metadata_calls[0][:2] == ["graph", "info"]
    assert runner.metadata_calls[1][:2] == ["graph", "build-order"]
    assert runner.cleanup_calls == [["cache", "clean", "--source", "--build", "--temp"]]
    assert all(call[0] not in {"install", "create"} for call in runner.build_calls)

    assert len(capture.operations) == 2
    assert all(operation.phase == "build" for operation in capture.operations)
    assert "main" in capture.sources
    frozen_marker = capture.sources["main"] / "source-marker.txt"
    assert frozen_marker.read_text(encoding="utf-8") == "original"
    actual_marker = tmp_path / "recipe" / "source-marker.txt"
    assert actual_marker.read_text(encoding="utf-8") == "changed"
    assert (capture.generated["main"] / "conan_toolchain.cmake").is_file()
    assert capture.graph_path.is_file()
    assert capture.build_order_path.is_file()
    assert capture.lockfile_path.is_file()
    assert "generate" in [event.phase for event in capture.phase_events]
    assert capture.phase_events[-1].phase == "build"

    graph = json.loads(capture.graph_path.read_text(encoding="utf-8"))
    assert any(node.get("recipe") == "Consumer" for node in graph["graph"]["nodes"].values())

    plan = build_replay_plan(loaded, capture, layout, UnixPlatform())
    replay_node = plan.nodes["main"]
    assert replay_node.root_ids["source"] == replay_node.root_ids["build"]
    assert replay_node.root_ids["source"] == replay_node.root_ids["generators"]
    assert plan.phases[0].operations[0].cwd.startswith("@@SNAPSHOT_ROOT:main-shared-")
    relocated_toolchain = replay_node.generated_source / "conan_toolchain.cmake"
    assert str(tmp_path / "recipe") not in relocated_toolchain.read_text(encoding="utf-8")


def test_actual_main_source_root_mismatch_fails_before_build_commands(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded, layout, runner = prepare(export_data, make_config_file, tmp_path)
    loaded.config.project.source_root = str(tmp_path / "wrong-source")

    with conan_home_session(loaded, layout, UnixPlatform(), runner=runner) as home:
        runner.metadata_calls.clear()
        with pytest.raises(ExportError, match="source root mismatch"):
            capture_project(loaded, layout, UnixPlatform(), home)

    assert len(runner.build_calls) == 1
    trace = layout.staging / "trace.jsonl"
    assert trace.is_file()
    assert trace.read_text(encoding="utf-8") == ""
    actual_marker = tmp_path / "recipe" / "source-marker.txt"
    assert actual_marker.read_text(encoding="utf-8") == "original"
