import os
from pathlib import Path, PurePosixPath
from typing import Any

import pytest

from conansnap.config.loader import load_config
from conansnap.layout import ExportLayout
from conansnap.model.capture import PhaseEvent, RawCapture
from conansnap.model.graph import NodeContext
from conansnap.model.replay import ReplayGeneratedFile
from conansnap.model.trace import CommandOperation
from conansnap.platforms.unix import UnixPlatform
from conansnap.replay.planner import build_replay_plan


def make_operation(
    node: NodeContext,
    sequence: int,
    command: str,
    layout: ExportLayout,
) -> CommandOperation:
    return CommandOperation(
        operation_id=f"op-{sequence:08d}",
        sequence=sequence,
        node=node,
        phase="build",
        command=command,
        cwd=node.build_folder or node.source_folder or "/",
        environment={
            "TOOLROOT": "/usr/lib",
            "CONAN_HOME": str(layout.conan_home),
            "PWD": str(layout.staging),
            "PATH": os.pathsep.join(["/usr/bin", "relative-bin"]),
        },
        shell=True,
        scope="build",
        ignore_errors=False,
        quiet=False,
        return_code=0,
    )


def test_replay_plan_preserves_shared_roots_and_raw_capture(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    export_data["prerequisites"] = {"system_roots": ["/usr"], "dependencies": []}
    loaded = load_config(make_config_file(export_data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    project = tmp_path / "project"
    project.mkdir()
    node = NodeContext(
        reference="main/1.0",
        package_id="main-package-id",
        context="host",
        recipe_folder=str(project),
        source_folder=str(project),
        build_folder=str(project),
        generators_folder=str(project),
        package_folder=None,
        consumer=True,
    )
    operations = (
        make_operation(node, 1, f'cmake -S "{project}" -B "{project}"', layout),
        make_operation(
            node,
            2,
            f'cmake --install "{project}" --prefix "{project}/install"',
            layout,
        ),
        make_operation(node, 3, f'cmake --build "{project}" --target package', layout),
    )
    frozen_source = layout.staging / "sources" / "main"
    frozen_source.mkdir(parents=True)
    (frozen_source / "CMakeLists.txt").write_text("project(main)", encoding="utf-8")
    generated_source = layout.staging / "generated" / "main"
    generated_source.mkdir(parents=True)
    toolchain = generated_source / "conan_toolchain.cmake"
    original_toolchain = f'set(TOOLCHAIN "{project}/conan_toolchain.cmake")\n'
    toolchain.write_text(original_toolchain, encoding="utf-8")
    binary_resource = generated_source / "resource.bin"
    binary_resource.write_bytes(b"\x00/usr/lib\x00" + str(project).encode() + b"-other\x00")
    capture = RawCapture(
        staging_root=layout.staging,
        operations=operations,
        phase_events=(
            PhaseEvent("event-1", 1, node, "generate"),
            PhaseEvent("event-2", 2, node, "build"),
        ),
        sources={"main": frozen_source},
        generated={"main": generated_source},
        graph_path=layout.staging / "metadata" / "graph.json",
        build_order_path=layout.staging / "metadata" / "build-order.json",
        lockfile_path=layout.staging / "metadata" / "conan.lock",
    )
    original_commands = [operation.command for operation in capture.operations]

    plan = build_replay_plan(loaded, capture, layout, UnixPlatform())

    replay_node = plan.nodes["main"]
    shared_id = "main-shared-0"
    assert replay_node.root_ids == {
        "source": shared_id,
        "build": shared_id,
        "generators": shared_id,
    }
    assert len(plan.phases) == 1
    configure, install, cpack = plan.phases[0].operations
    assert configure.command.endswith(' -DCMAKE_INSTALL_PREFIX="@@SNAPSHOT_ROOT:out-install@@"')
    assert configure.cwd == "@@SNAPSHOT_ROOT:main-shared-0@@"
    assert configure.environment["TOOLROOT"] == "@@SNAPSHOT_EXTERNAL_ROOT:external-0@@/lib"
    assert "CONAN_HOME" not in configure.environment
    assert "PWD" not in configure.environment
    assert '--prefix "@@SNAPSHOT_ROOT:out-install@@"' in install.command
    assert cpack.cpack is True
    assert plan.artifacts.build_roots == ("@@SNAPSHOT_ROOT:main-shared-0@@",)
    assert plan.artifacts.globs == ("*.tar.gz", "*.zip")
    assert replay_node.generated_text_files == (
        ReplayGeneratedFile(PurePosixPath("conan_toolchain.cmake"), "cmake"),
    )
    assert (replay_node.generated_source / "resource.bin").read_bytes() == (
        b"\x00/usr/lib\x00" + str(project).encode() + b"-other\x00"
    )
    assert len(plan.preparations) == 1
    assert plan.preparations[0].source_root_id == shared_id
    assert plan.preparations[0].generators_root_id == shared_id

    relocated_toolchain = replay_node.generated_source / "conan_toolchain.cmake"
    assert relocated_toolchain.read_text(encoding="utf-8") == (
        'set(TOOLCHAIN "@@SNAPSHOT_ROOT:main-shared-0@@/conan_toolchain.cmake")\n'
    )
    assert toolchain.read_text(encoding="utf-8") == original_toolchain
    assert [operation.command for operation in capture.operations] == original_commands


def test_planner_filters_host_environment_and_applies_config_overrides(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HOST_SECRET", "same-host-value")
    export_data["environment"] = {
        "CONFIG_VALUE": "configured",
        "CHANGED": "configured-change",
        "PATH": "relative-bin",
    }
    loaded = load_config(make_config_file(export_data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    project = tmp_path / "project"
    project.mkdir()
    node = NodeContext(
        reference="main/1.0",
        package_id="main-package-id",
        context="host",
        recipe_folder=str(project),
        source_folder=str(project),
        build_folder=str(project),
        generators_folder=str(project),
        package_folder=None,
        consumer=True,
    )
    operation = make_operation(node, 1, "echo ok", layout)
    operation = CommandOperation(
        operation_id=operation.operation_id,
        sequence=operation.sequence,
        node=operation.node,
        phase=operation.phase,
        command=operation.command,
        cwd=operation.cwd,
        environment={
            "HOST_SECRET": "same-host-value",
            "CHANGED": "recorded",
            "TOOL_VALUE": "kept",
            "PATH": "/usr/bin",
        },
        shell=True,
        scope="build",
        ignore_errors=False,
        quiet=False,
        return_code=0,
    )
    frozen_source = layout.staging / "sources" / "main"
    frozen_source.mkdir(parents=True)
    capture = RawCapture(
        staging_root=layout.staging,
        operations=(operation,),
        phase_events=(PhaseEvent("event-1", 1, node, "build"),),
        sources={"main": frozen_source},
        generated={},
        graph_path=layout.staging / "metadata" / "graph.json",
        build_order_path=layout.staging / "metadata" / "build-order.json",
        lockfile_path=layout.staging / "metadata" / "conan.lock",
    )

    plan = build_replay_plan(loaded, capture, layout, UnixPlatform())

    environment = plan.phases[0].operations[0].environment
    assert "HOST_SECRET" not in environment
    assert environment["TOOL_VALUE"] == "kept"
    assert environment["CHANGED"] == "configured-change"
    assert environment["CONFIG_VALUE"] == "configured"
    assert environment["PATH"] == "relative-bin"
