import os
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from conansnap.model.replay import ReplayPhase
from conansnap.snapshot.writer import write_snapshot

pytestmark = pytest.mark.integration


def make_artifact_snapshot(
    factory,
    tmp_path: Path,
    command: str,
    globs: tuple[str, ...],
    roots: tuple[str, ...] = ("@@SNAPSHOT_ROOT:main-build@@",),
) -> Path:
    plan = factory(tmp_path, artifact_globs=globs, artifact_roots=roots)
    operation = replace(
        plan.phases[0].operations[0],
        command=command,
        cwd="@@SNAPSHOT_ROOT:main-build@@",
    )
    plan = replace(plan, phases=(ReplayPhase("main", "build", (operation,)),))
    return write_snapshot(plan, tmp_path / "snapshot")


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


def assert_completed(completed, expected: int) -> None:
    assert completed.returncode == expected, (
        f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    )


def artifact_names(snapshot: Path) -> set[str]:
    return {path.name for path in (snapshot / "out/artifact").iterdir()}


def test_artifacts_use_full_relative_globs_dotfiles_recursion_and_case_sensitivity(
    replay_plan_factory, tmp_path: Path
) -> None:
    build = "@@SNAPSHOT_ROOT:main-build@@"
    command = f'''
mkdir -p "{build}/packages/nested" "{build}/other/packages" "{build}/.hidden" "{build}/nested"
printf deb > "{build}/packages/a.deb"
printf spaced > "{build}/packages/a package.deb"
printf ignored > "{build}/packages/nested/b.deb"
printf ignored > "{build}/other/packages/c.deb"
printf root > "{build}/root.tar.gz"
printf one > "{build}/packages/nested/one.tar.gz"
printf secret > "{build}/.hidden/.secret.tar.gz"
: > "{build}/empty.tar.gz"
printf upper > "{build}/upper.TGZ"
printf ignored > "{build}/lower.tgz"
printf zip > "{build}/root.zip"
printf ignored > "{build}/nested/ignored.zip"
'''
    snapshot = make_artifact_snapshot(
        replay_plan_factory,
        tmp_path,
        command,
        ("packages/*.deb", "**/*.tar.gz", "*.zip", "*.TGZ"),
    )

    completed = run_snapshot(snapshot, tmp_path / "caller")

    assert_completed(completed, 0)
    assert artifact_names(snapshot) == {
        "a.deb",
        "a package.deb",
        "root.tar.gz",
        "one.tar.gz",
        ".secret.tar.gz",
        "empty.tar.gz",
        "upper.TGZ",
        "root.zip",
    }


def test_artifacts_search_every_root_and_flatten_paths(replay_plan_factory, tmp_path: Path) -> None:
    build = "@@SNAPSHOT_ROOT:main-build@@"
    package = "@@SNAPSHOT_ROOT:main-package@@"
    command = f'''
mkdir -p "{build}/a" "{package}/b"
printf one > "{build}/a/one.tar.gz"
printf two > "{package}/b/two.zip"
'''
    snapshot = make_artifact_snapshot(
        replay_plan_factory,
        tmp_path,
        command,
        ("**/*.tar.gz", "**/*.zip"),
        (build, package),
    )

    completed = run_snapshot(snapshot, tmp_path / "caller")

    assert_completed(completed, 0)
    assert artifact_names(snapshot) == {"one.tar.gz", "two.zip"}
    assert not (snapshot / "out/artifact/a").exists()
    assert not (snapshot / "out/artifact/b").exists()


def test_artifacts_deduplicate_canonical_files_across_globs_and_nested_roots(
    replay_plan_factory, tmp_path: Path
) -> None:
    build = "@@SNAPSHOT_ROOT:main-build@@"
    command = f'''
mkdir -p "{build}/a"
printf package > "{build}/a/duplicate.tar.gz"
'''
    snapshot = make_artifact_snapshot(
        replay_plan_factory,
        tmp_path,
        command,
        ("**/*.tar.gz", "a/*.tar.gz", "*.tar.gz"),
        (build, f"{build}/a"),
    )

    completed = run_snapshot(snapshot, tmp_path / "caller")

    assert_completed(completed, 0)
    assert artifact_names(snapshot) == {"duplicate.tar.gz"}


def test_artifacts_detect_basename_collision_before_any_copy(
    replay_plan_factory, tmp_path: Path
) -> None:
    build = "@@SNAPSHOT_ROOT:main-build@@"
    command = f'''
mkdir -p "{build}/a" "{build}/b"
printf first > "{build}/a/duplicate.tar.gz"
printf second > "{build}/b/duplicate.tar.gz"
printf unique > "{build}/unique.zip"
'''
    snapshot = make_artifact_snapshot(
        replay_plan_factory,
        tmp_path,
        command,
        ("**/*.tar.gz", "*.zip"),
    )

    completed = run_snapshot(snapshot, tmp_path / "caller")

    assert_completed(completed, 1)
    assert "artifact basename collision for duplicate.tar.gz" in completed.stderr
    assert "a/duplicate.tar.gz" in completed.stderr
    assert "b/duplicate.tar.gz" in completed.stderr
    assert artifact_names(snapshot) == set()
    assert (snapshot / "work/main/build/a/duplicate.tar.gz").is_file()


def test_artifacts_ignore_inherited_shell_glob_options(
    replay_plan_factory, tmp_path: Path
) -> None:
    build = "@@SNAPSHOT_ROOT:main-build@@"
    snapshot = make_artifact_snapshot(
        replay_plan_factory,
        tmp_path,
        f'printf package > "{build}/demo.tar.gz"',
        ("*.tar.gz", "*.zip"),
    )
    environment = os.environ.copy()
    environment["BASHOPTS"] = "failglob"
    environment["GLOBIGNORE"] = "*"
    environment["SHELLOPTS"] = "errexit:noglob:nounset"

    completed = run_snapshot(snapshot, tmp_path / "caller", environment)

    assert_completed(completed, 0)
    assert artifact_names(snapshot) == {"demo.tar.gz"}


@pytest.mark.parametrize("only_empty", [False, True])
def test_artifacts_reject_missing_or_empty_results(
    replay_plan_factory, tmp_path: Path, only_empty: bool
) -> None:
    build = "@@SNAPSHOT_ROOT:main-build@@"
    command = f': > "{build}/empty.tar.gz"' if only_empty else "printf unmatched > other.txt"
    snapshot = make_artifact_snapshot(
        replay_plan_factory, tmp_path, command, ("*.tar.gz",)
    )
    stale = snapshot / "work/main/build/stale.tar.gz"
    stale.parent.mkdir(parents=True)
    stale.write_text("stale", encoding="utf-8")
    (snapshot / "out/artifact").mkdir(parents=True)
    (snapshot / "out/artifact/stale.zip").write_text("stale", encoding="utf-8")

    completed = run_snapshot(snapshot, tmp_path / "caller")

    assert_completed(completed, 1)
    if only_empty:
        assert "no non-empty regular file" in completed.stderr
        assert artifact_names(snapshot) == {"empty.tar.gz"}
    else:
        assert "no CPack artifacts matched" in completed.stderr
        assert artifact_names(snapshot) == set()
    assert not (snapshot / "out/artifact/stale.zip").exists()
    assert not stale.exists()
