from pathlib import Path
from typing import Any

from conansnap.config.loader import load_config
from conansnap.layout import ExportLayout
from conansnap.model.capture import PhaseEvent, RawCapture
from conansnap.model.file_ops import FileOperation
from conansnap.model.graph import NodeContext
from conansnap.model.trace import CommandOperation
from conansnap.platforms.unix import UnixPlatform
from conansnap.replay.planner import build_replay_plan


def test_planner_uses_node_scoped_roots_for_shared_source_folder(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "conanfile.py").write_text("", encoding="utf-8")
    export_data["project"] = {
        "recipe": "./project/conanfile.py",
        "source_root": "./project",
    }
    loaded = load_config(make_config_file(export_data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    shared_source = tmp_path / "cache" / "source"
    shared_source.mkdir(parents=True)
    build_a = tmp_path / "build-a"
    build_b = tmp_path / "build-b"
    package_a = tmp_path / "package-a"
    package_b = tmp_path / "package-b"
    node_a = NodeContext(
        "lib/1.0#rev",
        "package-a",
        "host",
        str(project),
        str(shared_source),
        str(build_a),
        str(build_a),
        str(package_a),
    )
    node_b = NodeContext(
        "lib/1.0#rev",
        "package-b",
        "build",
        str(project),
        str(shared_source),
        str(build_b),
        str(build_b),
        str(package_b),
    )
    sources: dict[str, Path] = {}
    generated: dict[str, Path] = {}
    operations: list[CommandOperation | FileOperation] = []
    events: list[PhaseEvent] = []
    sequence = 0
    for index, node in enumerate((node_a, node_b), start=1):
        source = layout.staging / "sources" / node.stable_id
        source.mkdir(parents=True)
        (source / "source.txt").write_text("source", encoding="utf-8")
        gen = layout.staging / "generated" / node.stable_id
        gen.mkdir(parents=True)
        (gen / "config.cmake").write_text(
            f'set(SRC "{shared_source}/source.txt")\n', encoding="utf-8"
        )
        sources[node.stable_id] = source
        generated[node.stable_id] = gen
        events.append(PhaseEvent(f"event-{index}", index, node, "build"))
        sequence += 1
        operations.append(
            CommandOperation(
                operation_id=f"op-{sequence:08d}",
                sequence=sequence,
                node=node,
                phase="build",
                command=f'test -f "{shared_source}/source.txt"',
                cwd=str(shared_source),
                environment={},
                shell=True,
                scope="build",
                ignore_errors=False,
                quiet=False,
                return_code=0,
            )
        )
    capture = RawCapture(
        staging_root=layout.staging,
        operations=tuple(operations),
        phase_events=tuple(events),
        sources=sources,
        generated=generated,
        graph_path=layout.staging / "metadata" / "graph.json",
        build_order_path=layout.staging / "metadata" / "build-order.json",
        lockfile_path=layout.staging / "metadata" / "conan.lock",
    )

    plan = build_replay_plan(loaded, capture, layout, UnixPlatform())

    command_a = plan.phases[0].operations[0]
    command_b = plan.phases[1].operations[0]
    assert isinstance(command_a, CommandOperation) is False
    assert isinstance(command_b, CommandOperation) is False
    assert command_a.cwd.startswith("@@SNAPSHOT_ROOT:")
    assert command_b.cwd.startswith("@@SNAPSHOT_ROOT:")
    assert command_a.cwd != command_b.cwd
    assert "@@SNAPSHOT_ROOT:" in command_a.command
    assert "@@SNAPSHOT_ROOT:" in command_b.command
    assert command_a.command != command_b.command
    node_a_template = plan.nodes[node_a.stable_id].generated_source
    node_b_template = plan.nodes[node_b.stable_id].generated_source
    assert node_a_template is not None and node_b_template is not None
    assert (node_a_template / "config.cmake").read_text(encoding="utf-8") != (
        node_b_template / "config.cmake"
    ).read_text(encoding="utf-8")


def test_planner_replays_package_only_node_and_skips_empty_build_phase(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "conanfile.py").write_text("", encoding="utf-8")
    export_data["project"] = {
        "recipe": "./project/conanfile.py",
        "source_root": "./project",
    }
    loaded = load_config(make_config_file(export_data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    source = layout.staging / "sources" / "node"
    source.mkdir(parents=True)
    (source / "header.h").write_text("int x;\n", encoding="utf-8")
    node = NodeContext(
        "head/1.0#rev",
        "package",
        "host",
        str(project),
        str(source),
        str(tmp_path / "build"),
        str(tmp_path / "generators"),
        str(tmp_path / "package"),
    )
    operation = FileOperation(
        operation_id="op-00000001",
        sequence=1,
        node=node,
        phase="package",
        cwd=str(tmp_path / "build"),
        api="conan.save",
        parameters={
            "path": str(tmp_path / "package" / "include" / "header.h"),
            "content": "int x;\n",
            "content_hex": "696e7420783b0a",
            "append": False,
            "encoding": "utf-8",
        },
    )
    empty_node = NodeContext(
        "empty/1.0#rev",
        "empty-package",
        "host",
        str(project),
        str(source),
        str(tmp_path / "empty-build"),
        str(tmp_path / "empty-generators"),
        str(tmp_path / "empty-package"),
    )
    capture = RawCapture(
        staging_root=layout.staging,
        operations=(operation,),
        phase_events=(
            PhaseEvent("event-0", 0, empty_node, "source"),
            PhaseEvent("event-1", 1, empty_node, "build"),
            PhaseEvent("event-2", 2, empty_node, "package"),
            PhaseEvent("event-3", 3, node, "build"),
            PhaseEvent("event-4", 4, node, "package"),
        ),
        sources={node.stable_id: source},
        generated={},
        graph_path=layout.staging / "metadata" / "graph.json",
        build_order_path=layout.staging / "metadata" / "build-order.json",
        lockfile_path=layout.staging / "metadata" / "conan.lock",
    )

    plan = build_replay_plan(loaded, capture, layout, UnixPlatform())

    assert [phase.phase for phase in plan.phases] == ["package"]
    assert list(plan.nodes) == [node.stable_id]
    assert len(plan.preparations) == 1
    assert plan.preparations[0].node_id == node.stable_id
