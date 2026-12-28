import json
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest

from conansnap.config.loader import load_config
from conansnap.layout import ExportLayout
from conansnap.model.capture import PhaseEvent, RawCapture
from conansnap.model.graph import NodeContext
from conansnap.model.trace import CommandOperation
from conansnap.platforms.unix import UnixPlatform
from conansnap.replay.planner import build_replay_plan
from conansnap.snapshot.writer import write_snapshot

pytestmark = pytest.mark.integration


def make_context(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    build_name: str = "build",
):
    project = tmp_path / "project"
    build = tmp_path / build_name
    generated = build / "generators"
    project.mkdir()
    generated.mkdir(parents=True)
    (project / "conanfile.py").write_text("", encoding="utf-8")
    export_data["project"] = {
        "recipe": "./project/conanfile.py",
        "source_root": "./project",
    }
    loaded = load_config(make_config_file(export_data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    frozen = layout.staging / "sources" / "main"
    frozen.mkdir(parents=True)
    (frozen / "source.txt").write_text("source", encoding="utf-8")
    node = NodeContext(
        reference="main/1.0",
        package_id=None,
        context="host",
        recipe_folder=str(project),
        source_folder=str(project),
        build_folder=str(build),
        generators_folder=str(generated),
        package_folder=None,
        consumer=True,
    )
    return loaded, layout, node, project, build, generated, frozen


def make_operation(node: NodeContext, build: Path, sequence: int, command: str, shell: bool = True):
    return CommandOperation(
        operation_id=f"op-{sequence:08d}",
        sequence=sequence,
        node=node,
        phase="build",
        command=command,
        cwd=str(build),
        environment={"PATH": "/usr/bin:/bin"},
        shell=shell,
        scope="build",
        ignore_errors=False,
        quiet=False,
        return_code=0,
    )


def make_capture(layout: ExportLayout, node: NodeContext, frozen: Path, generated: Path, operations):
    return RawCapture(
        staging_root=layout.staging,
        operations=tuple(operations),
        phase_events=(
            PhaseEvent("event-1", 1, node, "generate"),
            PhaseEvent("event-2", 2, node, "build"),
        ),
        sources={"main": frozen},
        generated={"main": generated},
        graph_path=layout.staging / "metadata" / "graph.json",
        build_order_path=layout.staging / "metadata" / "build-order.json",
        lockfile_path=layout.staging / "metadata" / "conan.lock",
    )


def run_snapshot(snapshot: Path, caller: Path):
    caller.mkdir(parents=True, exist_ok=True)
    return subprocess.run(
        ["/bin/bash", str(snapshot / "build.sh")],
        cwd=caller,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def assert_success(completed) -> None:
    assert completed.returncode == 0, (
        f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    )


def test_shell_false_executable_is_relocated_by_planner(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded, layout, node, project, build, generated, frozen = make_context(
        export_data, make_config_file, tmp_path
    )
    executable = project / "tool with space"
    executable.write_text("#!/bin/sh\nprintf package > demo.tar.gz\n", encoding="utf-8")
    executable.chmod(0o755)
    shutil.copy2(executable, frozen / executable.name)
    operation = make_operation(node, build, 1, str(executable), shell=False)
    capture = make_capture(layout, node, frozen, generated, (operation,))

    plan = build_replay_plan(loaded, capture, layout, UnixPlatform())

    assert plan.phases[0].operations[0].command == (
        "@@SNAPSHOT_ROOT:main-source@@/tool with space"
    )
    snapshot = write_snapshot(plan, tmp_path / "snapshot with space")
    completed = run_snapshot(snapshot, tmp_path / "caller")

    assert_success(completed)
    assert (snapshot / "out/artifact/demo.tar.gz").read_bytes() == b"package"


def test_generated_formats_and_read_only_modes_survive_relocation(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded, layout, node, project, build, generated, frozen = make_context(
        export_data, make_config_file, tmp_path, "сборка🚀"
    )
    cmake = generated / "unquoted.cmake"
    cmake.write_text(
        f"set(OUTPUT_FILE {build}/demo.tar.gz)\n"
        'file(WRITE "${OUTPUT_FILE}" "package")\n'
        f"set(BRACKET_OUTPUT [=[{build}/bracket.tar.gz]=])\n"
        'file(WRITE "${BRACKET_OUTPUT}" "bracket")\n',
        encoding="utf-8",
    )
    cmake.chmod(0o444)
    emitter = generated / "emit.bash"
    emitter.write_text(
        f"#!/bin/sh\nprintf shell > {build}/shell-output.txt\n", encoding="utf-8"
    )
    emitter.chmod(0o555)
    values = generated / "values.json"
    values.write_text(
        json.dumps({"output": str(build / "json output.txt"), "value": 1}) + "\n",
        encoding="utf-8",
    )
    values.chmod(0o444)
    unchanged = generated / "unchanged.txt"
    unchanged.write_text("unchanged\n", encoding="utf-8")
    unchanged.chmod(0o444)
    original_values = values.read_bytes()
    operations = (
        make_operation(node, build, 1, f'/bin/sh "{generated}/emit.bash"'),
        make_operation(node, build, 2, f'cmake -P "{generated}/unquoted.cmake"'),
    )
    capture = make_capture(layout, node, frozen, generated, operations)

    plan = build_replay_plan(loaded, capture, layout, UnixPlatform())

    formats = {item.path.as_posix(): item.format for item in plan.nodes["main"].generated_text_files}
    assert formats == {
        "emit.bash": "shell",
        "unchanged.txt": "plain",
        "unquoted.cmake": "cmake",
        "values.json": "json",
    }
    assert stat.S_IMODE(cmake.stat().st_mode) == 0o444
    snapshot = write_snapshot(plan, tmp_path / "snapshot with space")
    completed = run_snapshot(snapshot, tmp_path / "caller")

    assert_success(completed)
    work = snapshot / "work/main"
    assert (snapshot / "out/artifact/demo.tar.gz").read_bytes() == b"package"
    assert (snapshot / "out/artifact/bracket.tar.gz").read_bytes() == b"bracket"
    assert (work / "build/shell-output.txt").read_bytes() == b"shell"
    assert f"set(BRACKET_OUTPUT [=[{work}/build/bracket.tar.gz]=])" in (
        work / "build/generators/unquoted.cmake"
    ).read_text(encoding="utf-8")
    materialized_json = json.loads(
        (work / "build/generators/values.json").read_text(encoding="utf-8")
    )
    assert materialized_json["output"] == str(work / "build/json output.txt")
    assert (work / "build/generators/unchanged.txt").read_text(encoding="utf-8") == "unchanged\n"
    assert stat.S_IMODE((work / "build/generators/unchanged.txt").stat().st_mode) == 0o444
    assert stat.S_IMODE((work / "build/generators/unquoted.cmake").stat().st_mode) == 0o444
    assert stat.S_IMODE((work / "build/generators/emit.bash").stat().st_mode) == 0o555
    assert "@@SNAPSHOT_ROOT:main-build@@" in (
        snapshot / "generated/main/values.json"
    ).read_text(encoding="utf-8")
    assert values.read_bytes() == original_values
