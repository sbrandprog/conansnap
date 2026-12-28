from pathlib import Path, PurePosixPath
from typing import Any

import pytest

from conansnap.config.loader import load_config
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.model.capture import (
    AdditionalGeneratedTemplate,
    PhaseEvent,
    RawCapture,
)
from conansnap.model.graph import NodeContext
from conansnap.model.trace import CommandOperation
from conansnap.platforms.unix import UnixPlatform
from conansnap.replay.planner import build_replay_plan
from conansnap.snapshot.bash import render_build_script


def make_capture(
    tmp_path: Path,
    layout: ExportLayout,
    *,
    additional: tuple[AdditionalGeneratedTemplate, ...] = (),
    existing_generated: dict[str, Path] | None = None,
    extra_nodes: tuple[NodeContext, ...] = (),
    node: NodeContext | None = None,
) -> RawCapture:
    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    if node is None:
        node = NodeContext(
            reference="main/1.0",
            package_id="pid",
            context="host",
            recipe_folder=str(project),
            source_folder=str(project),
            build_folder=str(project),
            generators_folder=str(project),
            package_folder=None,
            consumer=True,
        )
    frozen = layout.staging / "sources" / node.stable_id
    frozen.mkdir(parents=True, exist_ok=True)
    (frozen / "main.c").write_text("int main(void){return 0;}\n", encoding="utf-8")
    operation = CommandOperation(
        operation_id="op-00000001",
        sequence=1,
        node=node,
        phase="build",
        command="echo ok",
        cwd=node.build_folder or str(project),
        environment={},
        shell=True,
        scope="build",
        ignore_errors=False,
        quiet=False,
        return_code=0,
    )
    events = [PhaseEvent("event-1", 1, node, "build")]
    for index, extra in enumerate(extra_nodes, start=2):
        events.append(PhaseEvent(f"event-{index}", index, extra, "build"))
    return RawCapture(
        staging_root=layout.staging,
        operations=(operation,),
        phase_events=tuple(events),
        sources={node.stable_id: frozen},
        generated=existing_generated or {},
        graph_path=layout.staging / "metadata" / "graph.json",
        build_order_path=layout.staging / "metadata" / "build-order.json",
        lockfile_path=layout.staging / "metadata" / "conan.lock",
        additional_generated=additional,
    )


def make_layout(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    rules: list[dict[str, Any]],
) -> tuple[Any, ExportLayout]:
    export_data["generated_capture"] = rules
    export_data["project"] = {
        "recipe": "./project/conanfile.py",
        "source_root": "./project",
    }
    loaded = load_config(make_config_file(export_data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    return loaded, layout


def add_template(
    layout: ExportLayout,
    node_id: str,
    rule_index: int,
    destination: str,
    content: bytes = b"state",
    source_role: str = "build",
) -> AdditionalGeneratedTemplate:
    staging_file = (
        layout.staging
        / "additional_generated"
        / f"{node_id}-{rule_index}-{source_role}.bin"
    )
    staging_file.parent.mkdir(parents=True, exist_ok=True)
    staging_file.write_bytes(content)
    return AdditionalGeneratedTemplate(
        node_id=node_id,
        rule_index=rule_index,
        destination=PurePosixPath(destination),
        staging_path=staging_file,
        source_role=source_role,
    )


def test_planner_merges_additional_generated_templates(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    loaded, layout = make_layout(
        export_data,
        make_config_file,
        tmp_path,
        [{"glob": "**/.configure-state.capture", "target_name": ".configure-state"}],
    )
    template = add_template(
        layout,
        "main",
        0,
        "nested/.configure-state",
        b'value="@@SNAPSHOT_ROOT:main-build@@"\n',
    )
    capture = make_capture(tmp_path, layout, additional=(template,))

    plan = build_replay_plan(loaded, capture, layout, UnixPlatform())

    node = plan.nodes["main"]
    assert node.generated_source is not None
    generated = node.generated_source / "nested/.configure-state"
    assert generated.is_file()
    assert str(tmp_path / "project") not in generated.read_text(encoding="utf-8")
    assert any(
        item.path == PurePosixPath("nested/.configure-state")
        for item in node.generated_text_files
    )


def test_planner_requires_required_rule_match_after_exclusions(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    loaded, layout = make_layout(
        export_data,
        make_config_file,
        tmp_path,
        [{"glob": "**/*.capture", "required": True}],
    )
    capture = make_capture(tmp_path, layout)

    with pytest.raises(ExportError, match="Required generated capture rule"):
        build_replay_plan(loaded, capture, layout, UnixPlatform())

    layout2 = ExportLayout.create(loaded, temp_root=tmp_path / "automatic2")
    cmake_pkg = tmp_path / "cmake-pkg"
    cmake_pkg.mkdir()
    cmake_node = NodeContext(
        reference="cmake/1.0#rev",
        package_id="pid",
        context="build",
        recipe_folder=str(tmp_path),
        source_folder=str(tmp_path),
        build_folder=str(tmp_path),
        generators_folder=str(tmp_path),
        package_folder=str(cmake_pkg),
    )
    template = add_template(layout2, cmake_node.stable_id, 0, ".configure-state")
    capture2 = make_capture(
        tmp_path,
        layout2,
        additional=(template,),
        extra_nodes=(cmake_node,),
    )
    with pytest.raises(ExportError, match="Required generated capture rule"):
        build_replay_plan(loaded, capture2, layout2, UnixPlatform())


def test_planner_rejects_additional_generated_conflicts_and_discards_excluded(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    loaded, layout = make_layout(
        export_data,
        make_config_file,
        tmp_path,
        [{"glob": "**/*.capture", "required": False}],
    )
    first = add_template(layout, "main", 0, ".configure-state", b"a")
    second = layout.staging / "additional_generated" / "second.bin"
    second.parent.mkdir(parents=True, exist_ok=True)
    second.write_bytes(b"b")
    duplicate = AdditionalGeneratedTemplate(
        "main", 0, PurePosixPath(".configure-state"), second
    )
    capture = make_capture(tmp_path, layout, additional=(first, duplicate))
    with pytest.raises(ExportError, match="Conflicting additional generated"):
        build_replay_plan(loaded, capture, layout, UnixPlatform())

    generated_dir = layout.staging / "generated" / "main"
    generated_dir.mkdir(parents=True)
    (generated_dir / ".configure-state").write_text("existing", encoding="utf-8")
    layout2 = ExportLayout.create(loaded, temp_root=tmp_path / "automatic2")
    generated_dir2 = layout2.staging / "generated" / "main"
    generated_dir2.mkdir(parents=True)
    (generated_dir2 / ".configure-state").write_text("existing", encoding="utf-8")
    template = add_template(layout2, "main", 0, ".configure-state")
    capture2 = make_capture(
        tmp_path,
        layout2,
        additional=(template,),
        existing_generated={"main": generated_dir2},
    )
    with pytest.raises(ExportError, match="conflicts with existing generated"):
        build_replay_plan(loaded, capture2, layout2, UnixPlatform())

    cmake_pkg = tmp_path / "cmake-pkg"
    cmake_pkg.mkdir(exist_ok=True)
    cmake_node = NodeContext(
        reference="cmake/1.0#rev",
        package_id="pid",
        context="build",
        recipe_folder=str(tmp_path),
        source_folder=str(tmp_path),
        build_folder=str(tmp_path),
        generators_folder=str(tmp_path),
        package_folder=str(cmake_pkg),
    )
    layout3 = ExportLayout.create(loaded, temp_root=tmp_path / "automatic3")
    excluded_template = add_template(
        layout3, cmake_node.stable_id, 0, "excluded.capture"
    )
    capture3 = make_capture(
        tmp_path,
        layout3,
        additional=(excluded_template,),
        extra_nodes=(cmake_node,),
    )
    plan = build_replay_plan(loaded, capture3, layout3, UnixPlatform())
    assert plan.nodes["main"].generated_source is None


def test_planner_materializes_additional_templates_in_their_registered_roots(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    loaded, layout = make_layout(
        export_data,
        make_config_file,
        tmp_path,
        [{"glob": "**/*.capture", "required": False}],
    )
    project = tmp_path / "project"
    build = tmp_path / "build"
    generators = build / "generators"
    build.mkdir()
    generators.mkdir(parents=True)
    node = NodeContext(
        reference="main/1.0",
        package_id="pid",
        context="host",
        recipe_folder=str(project),
        source_folder=str(project),
        build_folder=str(build),
        generators_folder=str(generators),
        package_folder=None,
        consumer=True,
    )
    existing = layout.staging / "generated" / "main"
    existing.mkdir(parents=True)
    (existing / "conan_toolchain.cmake").write_text(
        f'set(ROOT "{generators}")\n', encoding="utf-8"
    )
    build_template = add_template(
        layout,
        "main",
        0,
        "sub/.configure-state",
        b'value="@@SNAPSHOT_ROOT:main-build@@"\n',
        source_role="build",
    )
    generators_template = add_template(
        layout,
        "main",
        0,
        "gen.capture",
        b"generated",
        source_role="generators",
    )
    capture = make_capture(
        tmp_path,
        layout,
        additional=(build_template, generators_template),
        existing_generated={"main": existing},
        node=node,
    )

    plan = build_replay_plan(loaded, capture, layout, UnixPlatform())

    replay_node = plan.nodes["main"]
    assert replay_node.root_ids["build"] == "main-build"
    assert replay_node.root_ids["generators"] == "main-generators"
    entries = {entry.destination.as_posix(): entry for entry in replay_node.generated_files}
    assert entries["sub/.configure-state"].root_id == "main-build"
    assert entries["sub/.configure-state"].format == "plain"
    assert entries["conan_toolchain.cmake"].root_id == "main-generators"
    assert entries["gen.capture"].root_id == "main-generators"
    build_file = replay_node.generated_source / entries["sub/.configure-state"].storage_path
    assert build_file.read_text(encoding="utf-8") == (
        'value="@@SNAPSHOT_ROOT:main-build@@"\n'
    )
    assert plan.preparations[0].generators_root_id == "main-generators"


def test_planner_allows_same_destination_in_distinct_roots_and_falls_back_storage(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    loaded, layout = make_layout(
        export_data,
        make_config_file,
        tmp_path,
        [{"glob": "**/*.capture", "required": False}],
    )
    project = tmp_path / "project"
    build = tmp_path / "build"
    generators = tmp_path / "generators"
    build.mkdir()
    generators.mkdir()
    node = NodeContext(
        reference="main/1.0",
        package_id="pid",
        context="host",
        recipe_folder=str(project),
        source_folder=str(project),
        build_folder=str(build),
        generators_folder=str(generators),
        package_folder=None,
        consumer=True,
    )
    build_template = add_template(
        layout, "main", 0, ".state", b"from-build", source_role="build"
    )
    generators_template = add_template(
        layout, "main", 0, ".state", b"from-generators", source_role="generators"
    )
    capture = make_capture(
        tmp_path,
        layout,
        additional=(build_template, generators_template),
        node=node,
    )

    plan = build_replay_plan(loaded, capture, layout, UnixPlatform())

    replay_node = plan.nodes["main"]
    entries = {entry.root_id: entry for entry in replay_node.generated_files}
    assert entries["main-build"].destination == PurePosixPath(".state")
    assert entries["main-generators"].destination == PurePosixPath(".state")
    assert entries["main-build"].storage_path != entries["main-generators"].storage_path
    assert (
        replay_node.generated_source / entries["main-build"].storage_path
    ).read_text(encoding="utf-8") == "from-build"
    assert (
        replay_node.generated_source / entries["main-generators"].storage_path
    ).read_text(encoding="utf-8") == "from-generators"


def test_planner_additional_generated_without_generators_root(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    loaded, layout = make_layout(
        export_data,
        make_config_file,
        tmp_path,
        [{"glob": "**/*.capture", "required": False}],
    )
    project = tmp_path / "project"
    build = tmp_path / "build"
    project.mkdir()
    build.mkdir()
    node = NodeContext(
        reference="main/1.0",
        package_id="pid",
        context="host",
        recipe_folder=str(project),
        source_folder=str(project),
        build_folder=str(build),
        generators_folder=None,
        package_folder=None,
        consumer=True,
    )
    template = add_template(
        layout, "main", 0, "captured.capture", b"captured", source_role="build"
    )
    capture = make_capture(tmp_path, layout, additional=(template,), node=node)

    plan = build_replay_plan(loaded, capture, layout, UnixPlatform())

    replay_node = plan.nodes["main"]
    assert replay_node.root_ids == {"source": "main-source", "build": "main-build"}
    assert replay_node.generated_files[0].root_id == "main-build"
    assert plan.preparations[0].generators_root_id is None
    script = render_build_script(plan)
    assert "conansnap_prepare_node " in script
