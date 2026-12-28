import os
import subprocess
from dataclasses import replace
from pathlib import Path, PurePosixPath

import pytest

from conansnap.model.replay import ReplayGeneratedFile, ReplayPhase
from conansnap.snapshot.writer import write_snapshot

pytestmark = pytest.mark.integration


def cmake_double_quoted(value: Path) -> str:
    text = str(value).replace("\\", "\\\\")
    return text.replace("$", "\\$").replace(";", "\\;").replace('"', '\\"')


def run_snapshot(snapshot: Path, caller: Path, env: dict[str, str] | None = None):
    caller.mkdir(parents=True, exist_ok=True)
    return subprocess.run(
        ["/bin/bash", str(snapshot / "build.sh")],
        cwd=caller,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def assert_completed(completed, expected: int = 0) -> None:
    assert completed.returncode == expected, (
        f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    )


def test_runner_relocates_restores_environment_and_recreates_work_on_every_run(
    replay_plan_factory, tmp_path: Path
) -> None:
    plan = replay_plan_factory(tmp_path)
    original = plan.phases[0].operations[0]
    build = "@@SNAPSHOT_ROOT:main-build@@"
    command = (
        f'printf "%s\\n" "$PWD" > "{build}/pwd.txt"\n'
        f'printf "%s" "$CUSTOM" > "{build}/custom.txt"\n'
        f'printf "%s" "${{PARENT_SECRET-unset}}" > "{build}/parent.txt"\n'
        'printf "changed\\n" >> source.txt\n'
        f'printf first >> "{build}/order.txt"\n'
    )
    first = replace(
        original,
        original_operation_id="op-environment",
        command=command,
        cwd="@@SNAPSHOT_ROOT:main-source@@",
        environment={"CUSTOM": 'value $HOME ; "quoted"', "PATH": "/usr/bin:/bin"},
    )
    second = replace(
        original,
        original_operation_id="op-artifact",
        command=(
            f'printf second >> "{build}/order.txt"\n'
            f'printf package > "{build}/demo.tar.gz"'
        ),
        cwd=build,
    )
    plan = replace(plan, phases=(ReplayPhase("main", "build", (first, second)),))
    snapshot = write_snapshot(plan, tmp_path / "snapshot ; $release ' \" \\ [1]")
    caller = tmp_path / "caller one"
    environment = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(tmp_path / "home"),
        "CUSTOM": "parent-value",
        "PARENT_SECRET": "must-not-leak",
    }

    completed = run_snapshot(snapshot, caller, environment)

    assert_completed(completed)
    work = snapshot / "work/main"
    assert (work / "source/pwd.txt").exists() is False
    assert (work / "build/pwd.txt").read_text(encoding="utf-8").strip() == str(
        work / "source"
    )
    assert (work / "build/custom.txt").read_text(encoding="utf-8") == (
        'value $HOME ; "quoted"'
    )
    assert (work / "build/parent.txt").read_text(encoding="utf-8") == "unset"
    assert (work / "build/order.txt").read_text(encoding="utf-8") == "firstsecond"
    assert (work / "source/source.txt").read_text(encoding="utf-8") == "frozen\nchanged\n"
    assert (work / "generators/toolchain.cmake").read_text(encoding="utf-8") == (
        f'set(BUILD_ROOT "{cmake_double_quoted(work / "build")}")\n'
    )
    assert (snapshot / "out/artifact/demo.tar.gz").read_bytes() == b"package"
    assert not (caller / "work").exists()
    assert not (caller / "out").exists()

    (work / "source/stale.txt").write_text("stale", encoding="utf-8")
    (work / "source/source.txt").write_text("corrupted", encoding="utf-8")
    (work / "generators/toolchain.cmake").write_text("stale", encoding="utf-8")
    (snapshot / "out/artifact/stale.zip").write_text("stale", encoding="utf-8")

    completed = run_snapshot(snapshot, tmp_path / "caller two", environment)

    assert_completed(completed)
    assert not (work / "source/stale.txt").exists()
    assert (work / "source/source.txt").read_text(encoding="utf-8") == "frozen\nchanged\n"
    assert (work / "generators/toolchain.cmake").read_text(encoding="utf-8") == (
        f'set(BUILD_ROOT "{cmake_double_quoted(work / "build")}")\n'
    )
    assert not (snapshot / "out/artifact/stale.zip").exists()
    assert (work / "build/order.txt").read_text(encoding="utf-8") == "firstsecond"
    assert (snapshot / "sources/main/source.txt").read_text(encoding="utf-8") == "frozen\n"
    assert "@@SNAPSHOT_ROOT:main-build@@" in (
        snapshot / "generated/main/toolchain.cmake"
    ).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("expected", "ignore_errors", "actual", "succeeds"),
    [
        (0, False, 0, True),
        (0, False, 7, False),
        (7, True, 7, True),
        (7, True, 0, False),
        (7, True, 8, False),
        (125, True, 125, True),
    ],
)
def test_runner_requires_exact_recorded_return_code(
    replay_plan_factory,
    tmp_path: Path,
    expected: int,
    ignore_errors: bool,
    actual: int,
    succeeds: bool,
) -> None:
    plan = replay_plan_factory(tmp_path)
    artifact = plan.phases[0].operations[0]
    checked = replace(
        artifact,
        original_operation_id="op-checked",
        command=f"exit {actual}",
        return_code=expected,
        ignore_errors=ignore_errors,
    )
    plan = replace(plan, phases=(ReplayPhase("main", "build", (checked, artifact)),))
    snapshot = write_snapshot(plan, tmp_path / "snapshot")

    completed = run_snapshot(snapshot, tmp_path / "caller")

    assert_completed(completed, 0 if succeeds else 1)
    assert (snapshot / "out/artifact/demo.tar.gz").exists() is succeeds
    assert (snapshot / "work/main/source/source.txt").is_file()
    if not succeeds:
        assert "op-checked" in completed.stderr
        assert str(expected) in completed.stderr
        assert str(actual) in completed.stderr


def test_launch_failure_never_matches_recorded_command_status(
    replay_plan_factory, tmp_path: Path
) -> None:
    plan = replay_plan_factory(tmp_path)
    artifact = plan.phases[0].operations[0]
    checked = replace(
        artifact,
        original_operation_id="op-missing-cwd",
        command="exit 0",
        cwd="@@SNAPSHOT_ROOT:main-build@@/missing",
        return_code=125,
        ignore_errors=True,
    )
    plan = replace(plan, phases=(ReplayPhase("main", "build", (checked, artifact)),))
    snapshot = write_snapshot(plan, tmp_path / "snapshot")

    completed = run_snapshot(snapshot, tmp_path / "caller")

    assert_completed(completed, 1)
    assert "cannot enter operation working directory" in completed.stderr
    assert not (snapshot / "out/artifact/demo.tar.gz").exists()


def test_cpack_nonzero_result_fails_even_with_ignore_errors(
    replay_plan_factory, tmp_path: Path
) -> None:
    plan = replay_plan_factory(tmp_path)
    operation = replace(
        plan.phases[0].operations[0],
        original_operation_id="op-cpack",
        command="exit 7",
        cpack=True,
        ignore_errors=True,
    )
    plan = replace(plan, phases=(ReplayPhase("main", "build", (operation,)),))
    snapshot = write_snapshot(plan, tmp_path / "snapshot")

    completed = run_snapshot(snapshot, tmp_path / "caller")

    assert_completed(completed, 1)
    assert "CPack operation op-cpack failed with status 7" in completed.stderr
    assert (snapshot / "work").is_dir()


def test_build_and_package_share_one_working_copy(replay_plan_factory, tmp_path: Path) -> None:
    plan = replay_plan_factory(tmp_path)
    original = plan.phases[0].operations[0]
    build = replace(
        original,
        original_operation_id="op-build",
        command="printf changed > build-state.txt",
        cwd="@@SNAPSHOT_ROOT:main-source@@",
    )
    package = replace(
        original,
        original_operation_id="op-package",
        command=(
            "test -f @@SNAPSHOT_ROOT:main-source@@/build-state.txt\n"
            "printf package > @@SNAPSHOT_ROOT:main-build@@/demo.tar.gz"
        ),
        cwd="@@SNAPSHOT_ROOT:main-package@@",
    )
    plan = replace(
        plan,
        phases=(
            ReplayPhase("main", "build", (build,)),
            ReplayPhase("main", "package", (package,)),
        ),
    )
    snapshot = write_snapshot(plan, tmp_path / "snapshot")

    completed = run_snapshot(snapshot, tmp_path / "caller")

    assert_completed(completed)
    assert (snapshot / "work/main/source/build-state.txt").read_bytes() == b"changed"
    assert not (snapshot / "sources/main/build-state.txt").exists()
    assert (snapshot / "out/artifact/demo.tar.gz").read_bytes() == b"package"


def test_shell_false_executes_literal_executable_path(replay_plan_factory, tmp_path: Path) -> None:
    plan = replay_plan_factory(tmp_path)
    executable = plan.nodes["main"].frozen_source / "produce artifact"
    executable.write_text("#!/bin/sh\nprintf package > demo.tar.gz\n", encoding="utf-8")
    executable.chmod(0o755)
    operation = replace(
        plan.phases[0].operations[0],
        command="@@SNAPSHOT_ROOT:main-source@@/produce artifact",
        shell=False,
    )
    plan = replace(plan, phases=(ReplayPhase("main", "build", (operation,)),))
    snapshot = write_snapshot(plan, tmp_path / "snapshot")

    completed = run_snapshot(snapshot, tmp_path / "caller")

    assert_completed(completed)
    assert (snapshot / "out/artifact/demo.tar.gz").read_bytes() == b"package"


def test_shell_materialization_preserves_quoting_contexts(
    replay_plan_factory, tmp_path: Path
) -> None:
    plan = replay_plan_factory(tmp_path)
    generated = plan.nodes["main"].generated_source
    assert generated is not None
    emitter = generated / "emit.bash"
    emitter.write_text(
        '#!/bin/sh\nprintf generated > "@@SNAPSHOT_ROOT:main-build@@/generated.txt"\n',
        encoding="utf-8",
    )
    emitter.chmod(0o755)
    node = replace(
        plan.nodes["main"],
        generated_text_files=(
            *plan.nodes["main"].generated_text_files,
            ReplayGeneratedFile(PurePosixPath("emit.bash"), "shell"),
        ),
    )
    original = plan.phases[0].operations[0]
    run_emitter = replace(
        original,
        original_operation_id="op-emitter",
        command='"@@SNAPSHOT_ROOT:main-generators@@/emit.bash"',
    )
    unquoted = replace(
        original,
        original_operation_id="op-unquoted",
        command="printf unquoted > @@SNAPSHOT_ROOT:main-build@@/unquoted.txt",
    )
    single_quoted = replace(
        original,
        original_operation_id="op-single-quoted",
        command="printf package > '@@SNAPSHOT_ROOT:main-build@@/demo.tar.gz'",
    )
    plan = replace(
        plan,
        nodes={"main": node},
        phases=(ReplayPhase("main", "build", (run_emitter, unquoted, single_quoted)),),
    )
    snapshot = write_snapshot(plan, tmp_path / "snapshot $dollar ' \" \\")

    completed = run_snapshot(snapshot, tmp_path / "caller")

    assert_completed(completed)
    build = snapshot / "work/main/build"
    assert (build / "generated.txt").read_bytes() == b"generated"
    assert (build / "unquoted.txt").read_bytes() == b"unquoted"
    assert (snapshot / "out/artifact/demo.tar.gz").read_bytes() == b"package"


def test_runner_does_not_require_python_or_conan(replay_plan_factory, tmp_path: Path) -> None:
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("chmod", "cp", "dirname", "mkdir", "rm"):
        (tools / name).symlink_to(Path("/usr/bin") / name)
    plan = replay_plan_factory(tmp_path, system_path=str(tools))
    operation = replace(
        plan.phases[0].operations[0],
        command=(
            "if command -v python || command -v python3 || command -v conan; then exit 9; fi\n"
            'printf package > "@@SNAPSHOT_ROOT:main-build@@/demo.tar.gz"'
        ),
        environment={},
    )
    plan = replace(plan, phases=(ReplayPhase("main", "build", (operation,)),))
    snapshot = write_snapshot(plan, tmp_path / "snapshot")

    completed = run_snapshot(
        snapshot,
        tmp_path / "caller",
        {"PATH": os.defpath, "PYTHONPATH": "/invalid", "CONAN_HOME": str(tmp_path / "home")},
    )

    assert_completed(completed)
    assert (snapshot / "out/artifact/demo.tar.gz").is_file()
