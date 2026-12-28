import stat
import subprocess
from pathlib import Path, PurePosixPath
from typing import Any

import pytest

from conansnap.config.loader import load_config
from conansnap.layout import ExportLayout
from conansnap.model.capture import AdditionalGeneratedTemplate, PhaseEvent, RawCapture
from conansnap.model.graph import NodeContext
from conansnap.model.trace import CommandOperation
from conansnap.platforms.unix import UnixPlatform
from conansnap.replay.planner import build_replay_plan
from conansnap.snapshot.writer import write_snapshot

pytestmark = pytest.mark.integration


def test_additional_generated_materializes_in_roots_before_operation_and_resets(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "conanfile.py").write_text("", encoding="utf-8")
    build = tmp_path / "build"
    build.mkdir()
    generators = tmp_path / "generators"
    generators.mkdir()
    export_data["project"] = {
        "recipe": "./project/conanfile.py",
        "source_root": "./project",
    }
    export_data["generated_capture"] = [
        {"glob": "**/*.capture", "required": False}
    ]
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
        generators_folder=str(generators),
        package_folder=None,
        consumer=True,
    )
    staging_dir = layout.staging / "additional_generated"
    staging_dir.mkdir(parents=True)
    build_template_path = staging_dir / "build-state.bin"
    build_template_path.write_text(
        'state="@@SNAPSHOT_ROOT:main-build@@"\n',
        encoding="utf-8",
    )
    build_template_path.chmod(0o755)
    generators_template_path = staging_dir / "generator-state.bin"
    generators_template_path.write_text(
        'generator="@@SNAPSHOT_ROOT:main-generators@@"\n',
        encoding="utf-8",
    )
    generators_template_path.chmod(0o444)
    templates = (
        AdditionalGeneratedTemplate(
            node_id="main",
            rule_index=0,
            destination=PurePosixPath("sub/state.capture"),
            staging_path=build_template_path,
            source_role="build",
        ),
        AdditionalGeneratedTemplate(
            node_id="main",
            rule_index=0,
            destination=PurePosixPath("gen.capture"),
            staging_path=generators_template_path,
            source_role="generators",
        ),
    )
    operation = CommandOperation(
        operation_id="op-00000001",
        sequence=1,
        node=node,
        phase="build",
        command=(
            f'test -f "{build}/sub/state.capture" && '
            f'test -x "{build}/sub/state.capture" && '
            f'grep -F "{build}" "{build}/sub/state.capture" >/dev/null && '
            f'printf package > "{build}/demo.tar.gz"'
        ),
        cwd=str(build),
        environment={"PATH": "/usr/bin:/bin"},
        shell=True,
        scope="build",
        ignore_errors=False,
        quiet=False,
        return_code=0,
    )
    capture = RawCapture(
        staging_root=layout.staging,
        operations=(operation,),
        phase_events=(
            PhaseEvent("event-1", 1, node, "generate"),
            PhaseEvent("event-2", 2, node, "build"),
        ),
        sources={"main": frozen},
        generated={},
        graph_path=layout.staging / "metadata" / "graph.json",
        build_order_path=layout.staging / "metadata" / "build-order.json",
        lockfile_path=layout.staging / "metadata" / "conan.lock",
        additional_generated=templates,
    )

    plan = build_replay_plan(loaded, capture, layout, UnixPlatform())
    snapshot = write_snapshot(plan, tmp_path / "snapshot")

    def run() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["/bin/bash", str(snapshot / "build.sh")],
            cwd=tmp_path,
            env={"PATH": "/usr/bin:/bin"},
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    completed = run()
    assert completed.returncode == 0, completed.stderr
    work = snapshot / "work/main"
    build_state = work / "build/sub/state.capture"
    generator_state = work / "generators/gen.capture"
    assert build_state.read_text(encoding="utf-8") == (
        f'state="{snapshot}/work/main/build"\n'
    )
    assert generator_state.read_text(encoding="utf-8") == (
        f'generator="{snapshot}/work/main/generators"\n'
    )
    assert stat.S_IMODE(build_state.stat().st_mode) == 0o755
    assert stat.S_IMODE(generator_state.stat().st_mode) == 0o444
    assert "@@SNAPSHOT_ROOT:main-build@@" in (
        snapshot / "generated/main/sub/state.capture"
    ).read_text(encoding="utf-8")
    assert "@@SNAPSHOT_ROOT:main-generators@@" in (
        snapshot / "generated/main/gen.capture"
    ).read_text(encoding="utf-8")
    assert (snapshot / "out/artifact/demo.tar.gz").read_bytes() == b"package"

    build_state.chmod(0o644)
    build_state.write_text("corrupted", encoding="utf-8")
    generator_state.chmod(0o644)
    generator_state.write_text("corrupted", encoding="utf-8")

    completed = run()
    assert completed.returncode == 0, completed.stderr
    assert build_state.read_text(encoding="utf-8") == (
        f'state="{snapshot}/work/main/build"\n'
    )
    assert generator_state.read_text(encoding="utf-8") == (
        f'generator="{snapshot}/work/main/generators"\n'
    )
    assert stat.S_IMODE(build_state.stat().st_mode) == 0o755
    assert stat.S_IMODE(generator_state.stat().st_mode) == 0o444
    assert "@@SNAPSHOT_ROOT:main-build@@" in (
        snapshot / "generated/main/sub/state.capture"
    ).read_text(encoding="utf-8")
