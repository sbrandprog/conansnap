import subprocess
from dataclasses import replace
from pathlib import Path, PurePosixPath

import pytest

from conansnap.model.replay import ReplayFileOperation, ReplayGeneratedFile
from conansnap.snapshot.writer import write_snapshot

pytestmark = pytest.mark.integration


def test_external_executable_placeholder_resolves_through_operation_and_template_path(
    replay_plan_factory, tmp_path: Path
) -> None:
    tool_bin = tmp_path / "tools"
    tool_bin.mkdir()
    tool = tool_bin / "fake-tool"
    tool.write_text(
        '#!/bin/sh\nprintf resolved > "$1"\n',
        encoding="utf-8",
    )
    tool.chmod(0o755)
    path_value = "/usr/local/bin:/usr/bin:/bin"
    plan = replay_plan_factory(tmp_path, system_path=path_value)
    node = plan.nodes["main"]
    generated = node.generated_source
    assert generated is not None
    template = generated / "tool.cmake"
    template.write_text(
        'set(TOOL "@@SNAPSHOT_EXTERNAL_EXECUTABLE:fake-tool@@")\n',
        encoding="utf-8",
    )
    node = replace(
        node,
        generated_text_files=(
            *node.generated_text_files,
            ReplayGeneratedFile(PurePosixPath("tool.cmake"), "cmake"),
        ),
    )
    template_path = f"{tool_bin}:{path_value}"
    preparation = replace(plan.preparations[0], template_path=template_path)
    original = plan.phases[0].operations[0]
    operation = replace(
        original,
        original_operation_id="op-external",
        command=(
            '@@SNAPSHOT_EXTERNAL_EXECUTABLE:fake-tool@@ '
            '"@@SNAPSHOT_ROOT:main-build@@/result.txt"'
        ),
        environment={"PATH": f"{tool_bin}:{path_value}"},
    )
    plan = replace(
        plan,
        nodes={"main": node},
        preparations=(preparation,),
        phases=(replace(plan.phases[0], operations=(operation, original)),),
    )
    snapshot = write_snapshot(plan, tmp_path / "snapshot")

    completed = subprocess.run(
        ["/bin/bash", str(snapshot / "build.sh")],
        cwd=tmp_path,
        env={"PATH": "/usr/local/bin:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert (snapshot / "work/main/build/result.txt").read_text(encoding="utf-8") == "resolved"
    materialized = (snapshot / "work/main/generators/tool.cmake").read_text(encoding="utf-8")
    assert str(tool) in materialized.replace("\\\\", "\\")


def test_external_executable_resolves_after_path_placeholder_materialization(
    replay_plan_factory, tmp_path: Path
) -> None:
    plan = replay_plan_factory(tmp_path, system_path="/usr/bin:/bin")
    node = plan.nodes["main"]
    tools = node.frozen_source / "tools"
    tools.mkdir()
    tool = tools / "source-tool"
    tool.write_text('#!/bin/sh\nprintf source > "$1"\n', encoding="utf-8")
    tool.chmod(0o755)
    operation = replace(
        plan.phases[0].operations[0],
        original_operation_id="op-source-tool",
        command=(
            '@@SNAPSHOT_EXTERNAL_EXECUTABLE:source-tool@@ '
            '"@@SNAPSHOT_ROOT:main-build@@/from-path.txt"'
        ),
        environment={
            "PATH": "@@SNAPSHOT_ROOT:main-source@@/tools:/usr/bin:/bin"
        },
    )
    original = plan.phases[0].operations[0]
    plan = replace(
        plan,
        phases=(
            replace(plan.phases[0], operations=(operation, original)),
        ),
    )
    snapshot = write_snapshot(plan, tmp_path / "snapshot")

    completed = subprocess.run(
        ["/bin/bash", str(snapshot / "build.sh")],
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert (snapshot / "work/main/build/from-path.txt").read_text(encoding="utf-8") == "source"


def test_external_executable_resolves_relative_path_from_operation_cwd_and_template_cwd(
    replay_plan_factory, tmp_path: Path
) -> None:
    plan = replay_plan_factory(tmp_path, system_path="/usr/bin:/bin")
    node = plan.nodes["main"]
    tools = node.frozen_source / "tools"
    tools.mkdir()
    tool = tools / "rel-tool"
    tool.write_text('#!/bin/sh\nprintf relative > "$1"\n', encoding="utf-8")
    tool.chmod(0o755)
    generated = node.generated_source
    assert generated is not None
    (generated / "relative.cmake").write_text(
        'set(TOOL "@@SNAPSHOT_EXTERNAL_EXECUTABLE:rel-tool@@")\n',
        encoding="utf-8",
    )
    node = replace(
        node,
        generated_text_files=(
            *node.generated_text_files,
            ReplayGeneratedFile(PurePosixPath("relative.cmake"), "cmake"),
        ),
    )
    preparation = replace(
        plan.preparations[0],
        template_path="tools:/usr/bin:/bin",
        template_cwd="@@SNAPSHOT_ROOT:main-source@@",
    )
    original = plan.phases[0].operations[0]
    operation = replace(
        original,
        original_operation_id="op-relative-tool",
        command=(
            '@@SNAPSHOT_EXTERNAL_EXECUTABLE:rel-tool@@ '
            '"@@SNAPSHOT_ROOT:main-build@@/relative.txt"'
        ),
        cwd="@@SNAPSHOT_ROOT:main-source@@",
        environment={"PATH": "tools:/usr/bin:/bin"},
    )
    plan = replace(
        plan,
        nodes={"main": node},
        preparations=(preparation,),
        phases=(replace(plan.phases[0], operations=(operation, original)),),
    )
    snapshot = write_snapshot(plan, tmp_path / "snapshot")

    completed = subprocess.run(
        ["/bin/bash", str(snapshot / "build.sh")],
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert (snapshot / "work/main/build/relative.txt").read_text(encoding="utf-8") == "relative"
    materialized = (snapshot / "work/main/generators/relative.cmake").read_text(
        encoding="utf-8"
    )
    assert str(snapshot / "work/main/source/tools/rel-tool") in materialized


def test_file_operation_does_not_reuse_previous_command_resolution_path(
    replay_plan_factory, tmp_path: Path
) -> None:
    plan = replay_plan_factory(tmp_path, system_path="/usr/bin:/bin")
    node = plan.nodes["main"]
    tools = node.frozen_source / "tools"
    tools.mkdir()
    tool = tools / "file-tool"
    tool.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    tool.chmod(0o755)
    original = plan.phases[0].operations[0]
    command = replace(
        original,
        original_operation_id="op-before-file",
        command="true",
        environment={"PATH": "@@SNAPSHOT_ROOT:main-source@@/tools:/usr/bin:/bin"},
    )
    file_operation = ReplayFileOperation(
        original_operation_id="op-save-placeholder",
        api="conan.save",
        cwd="@@SNAPSHOT_ROOT:main-build@@",
        parameters={
            "path": "@@SNAPSHOT_ROOT:main-build@@/saved.txt",
            "content": "tool=@@SNAPSHOT_EXTERNAL_EXECUTABLE:file-tool@@\n",
            "content_hex": "",
            "append": False,
            "encoding": "utf-8",
        },
    )
    plan = replace(
        plan,
        phases=(replace(plan.phases[0], operations=(command, file_operation)),),
    )
    snapshot = write_snapshot(plan, tmp_path / "snapshot")

    completed = subprocess.run(
        ["/bin/bash", str(snapshot / "build.sh")],
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode != 0
    assert "external executable not found in PATH: file-tool" in completed.stderr


def test_empty_operation_path_does_not_fall_back_to_system_path(
    replay_plan_factory, tmp_path: Path
) -> None:
    plan = replay_plan_factory(tmp_path, system_path="/usr/bin:/bin")
    operation = replace(
        plan.phases[0].operations[0],
        original_operation_id="op-empty-path",
        command="@@SNAPSHOT_EXTERNAL_EXECUTABLE:sh@@ -c true",
        environment={"PATH": ""},
    )
    plan = replace(plan, phases=(replace(plan.phases[0], operations=(operation,)),))
    snapshot = write_snapshot(plan, tmp_path / "snapshot")
    completed = subprocess.run(
        ["/bin/bash", str(snapshot / "build.sh")],
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode != 0
    assert "external executable not found in PATH: sh" in completed.stderr


def test_missing_external_executable_fails_replay(
    replay_plan_factory, tmp_path: Path
) -> None:
    plan = replay_plan_factory(tmp_path, system_path="/usr/bin:/bin")
    operation = replace(
        plan.phases[0].operations[0],
        original_operation_id="op-missing-tool",
        command="@@SNAPSHOT_EXTERNAL_EXECUTABLE:missing-conansnap-tool@@ --version",
        environment={"PATH": "/usr/bin:/bin"},
    )
    plan = replace(plan, phases=(replace(plan.phases[0], operations=(operation,)),))
    snapshot = write_snapshot(plan, tmp_path / "snapshot")

    completed = subprocess.run(
        ["/bin/bash", str(snapshot / "build.sh")],
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode != 0
    assert "external executable not found in PATH: missing-conansnap-tool" in completed.stderr
