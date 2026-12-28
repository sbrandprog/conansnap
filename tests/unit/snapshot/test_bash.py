import subprocess
from dataclasses import replace
from pathlib import Path

from conansnap.model.replay import ArtifactPlan, ReplayPhase
from conansnap.snapshot.bash import render_build_script


def test_renderer_embeds_ordered_operations_and_all_artifact_inputs(
    replay_plan_factory, tmp_path: Path
) -> None:
    plan = replay_plan_factory(tmp_path)
    original = plan.phases[0].operations[0]
    first = replace(original, original_operation_id="op-first", command="first-command")
    second = replace(original, original_operation_id="op-second", command="second-command")
    plan = replace(
        plan,
        phases=(ReplayPhase("main", "build", (first, second)),),
        artifacts=ArtifactPlan(
            globs=("**/*.tar.gz", "packages/*.deb", "*.zip"),
            build_roots=(
                "@@SNAPSHOT_ROOT:main-build@@",
                "@@SNAPSHOT_ROOT:main-package@@",
            ),
        ),
    )

    script = render_build_script(plan)
    script_path = tmp_path / "build.sh"
    script_path.write_text(script, encoding="utf-8")

    assert script.index("op-first") < script.index("op-second")
    assert "first-command" in script
    assert "second-command" in script
    assert "@@SNAPSHOT_ROOT:main-build@@" in script
    assert "@@SNAPSHOT_ROOT:main-package@@" in script
    assert "**/*.tar.gz" in script
    assert "packages/*.deb" in script
    assert "*.zip" in script
    assert "import conansnap" not in script
    assert "importlib" not in script
    subprocess.run(["/bin/bash", "-n", str(script_path)], check=True)


def test_renderer_converts_signal_return_code_to_shell_status(
    replay_plan_factory, tmp_path: Path
) -> None:
    plan = replay_plan_factory(tmp_path)
    operation = replace(plan.phases[0].operations[0], return_code=-15)
    plan = replace(plan, phases=(ReplayPhase("main", "build", (operation,)),))

    script = render_build_script(plan)

    assert "op-artifact 143 1 0 0 0" in script
