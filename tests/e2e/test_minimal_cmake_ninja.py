import hashlib
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from conansnap.capture.build import capture_project
from conansnap.cli import main
from conansnap.conan.home import conan_home_session
from conansnap.config.loader import load_config
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform
from conansnap.replay.planner import build_replay_plan
from conansnap.snapshot.writer import write_snapshot

pytestmark = pytest.mark.e2e


def tree_hashes(root: Path) -> dict[str, str]:
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            result[path.relative_to(root).as_posix()] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return result


def run_snapshot(snapshot: Path, caller: Path, environment: dict[str, str]):
    caller.mkdir(parents=True, exist_ok=True)
    return subprocess.run(
        ["/bin/bash", str(snapshot / "build.sh")],
        cwd=caller,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )


def assert_success(completed) -> None:
    assert completed.returncode == 0, (
        f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    )


def archive_contents(archive: Path) -> str:
    completed = subprocess.run(
        ["cmake", "-E", "tar", "tf", str(archive)],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return completed.stdout


def test_cmake_cpack_snapshot_relocates_and_runs_twice_without_conan(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    project = tmp_path / "project with spaces"
    shutil.copytree(fixture_root / "projects/minimal_cmake", project)
    shutil.copytree(fixture_root / "conan_config", tmp_path / "conan-config")
    (tmp_path / "conan.lock").write_text('{"version": "0.5"}\n', encoding="utf-8")
    export_data["project"] = {
        "recipe": "./project with spaces/conanfile.py",
        "source_root": "./project with spaces",
    }
    export_data["conan_home"] = {
        "path": "./isolated-home",
        "config_install": [{"source": "./conan-config", "type": "dir"}],
    }
    export_data["artifacts"] = {"globs": ["*.tar.gz"]}
    loaded = load_config(make_config_file(export_data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    platform = UnixPlatform()

    with conan_home_session(loaded, layout, platform) as home:
        capture = capture_project(loaded, layout, platform, home)
    plan = build_replay_plan(loaded, capture, layout, platform)
    output = write_snapshot(plan, layout.output)

    assert len(capture.operations) == 4
    configure, build, install, cpack = plan.phases[0].operations
    assert configure.command.endswith(
        ' -DCMAKE_INSTALL_PREFIX="@@SNAPSHOT_ROOT:out-install@@"'
    )
    assert '--prefix "@@SNAPSHOT_ROOT:out-install@@"' in install.command
    assert cpack.cpack
    assert {path.name for path in output.iterdir()} == {"build.sh", "sources", "generated"}
    script = output / "build.sh"
    script_text = script.read_text(encoding="utf-8")
    assert str(project) not in script_text
    assert str(layout.conan_home) not in script_text
    assert str(layout.staging) not in script_text
    subprocess.run(["/bin/bash", "-n", str(script)], check=True)
    original_hashes = tree_hashes(output)

    snapshot = tmp_path / "relocated snapshots/snapshot $release"
    snapshot.parent.mkdir()
    shutil.copytree(output, snapshot)
    shutil.rmtree(project)
    shutil.rmtree(layout.staging)
    shutil.rmtree(layout.conan_home)

    empty_conan_home = tmp_path / "empty-conan-home"
    empty_conan_home.mkdir()
    runner_home = tmp_path / "runner-home"
    runner_home.mkdir()
    environment = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(runner_home),
        "CONAN_HOME": str(empty_conan_home),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
    }
    assert shutil.which("conan", path=environment["PATH"]) is None

    completed = run_snapshot(snapshot, tmp_path / "caller one", environment)

    assert_success(completed)
    installed = snapshot / "out/install/bin/conansnap_minimal"
    assert installed.is_file()
    executable = subprocess.run(
        [str(installed)], capture_output=True, text=True, check=True, timeout=30
    )
    assert executable.stdout.strip() == "conansnap-minimal"
    archive = snapshot / "out/artifact/conansnap-minimal.tar.gz"
    assert archive.is_file()
    assert archive.stat().st_size > 0
    first_archive_contents = archive_contents(archive)
    assert "bin/conansnap_minimal" in first_archive_contents
    assert list(empty_conan_home.iterdir()) == []

    work_main = snapshot / "work/main"
    (work_main / "stale.file").write_text("stale", encoding="utf-8")
    working_main = next(work_main.rglob("main.c"))
    working_main.write_text("corrupted", encoding="utf-8")
    (snapshot / "out/install/stale.file").write_text("stale", encoding="utf-8")
    (snapshot / "out/artifact/stale.tar.gz").write_text("stale", encoding="utf-8")

    completed = run_snapshot(snapshot, tmp_path / "caller two", environment)

    assert_success(completed)
    assert not (work_main / "stale.file").exists()
    assert working_main.read_text(encoding="utf-8") == (
        fixture_root / "projects/minimal_cmake/main.c"
    ).read_text(encoding="utf-8")
    assert not (snapshot / "out/install/stale.file").exists()
    assert not (snapshot / "out/artifact/stale.tar.gz").exists()
    assert archive.is_file()
    assert archive_contents(archive) == first_archive_contents
    assert installed.is_file()
    assert list(empty_conan_home.iterdir()) == []
    assert tree_hashes(output) == original_hashes
    assert not (output / "work").exists()
    assert not (output / "out").exists()


def prepare_cli_project(
    tmp_path: Path,
    export_data: dict[str, Any],
    make_config_file: Any,
    artifacts_globs: list[str],
) -> tuple[Path, Path]:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    project = tmp_path / "project with spaces"
    shutil.copytree(fixture_root / "projects/minimal_cmake", project)
    shutil.copytree(fixture_root / "conan_config", tmp_path / "conan-config")
    (tmp_path / "conan.lock").write_text('{"version": "0.5"}\n', encoding="utf-8")
    export_data["project"] = {
        "recipe": "./project with spaces/conanfile.py",
        "source_root": "./project with spaces",
    }
    export_data["output"] = "./snapshot output"
    export_data["conan_home"] = {
        "path": "./isolated-home",
        "config_install": [{"source": "./conan-config", "type": "dir"}],
    }
    export_data["artifacts"] = {"globs": artifacts_globs}
    return make_config_file(export_data), tmp_path / "snapshot output"


def install_fixed_temp_platform(monkeypatch: pytest.MonkeyPatch, temp_root: Path) -> None:
    temp_root.mkdir()

    class FixedTempPlatform(UnixPlatform):
        def temporary_root(self) -> Path:
            return temp_root

    monkeypatch.setattr("conansnap.cli.current_platform", lambda: FixedTempPlatform())


def test_full_cli_export_runs_verification_and_prints_snapshot_path(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config_path, output = prepare_cli_project(
        tmp_path, export_data, make_config_file, ["*.tar.gz"]
    )
    temp_root = tmp_path / "export temporary"
    install_fixed_temp_platform(monkeypatch, temp_root)

    assert main(["--config", str(config_path)]) == 0

    captured = capsys.readouterr()
    assert captured.out.strip() == str(output)
    assert {path.name for path in output.iterdir()} == {"build.sh", "sources", "generated"}
    assert not (output / "work").exists()
    assert not (output / "out").exists()
    assert list(temp_root.glob("conansnap verify*")) == []


def test_cli_export_fails_when_verification_produces_no_artifacts(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config_path, output = prepare_cli_project(
        tmp_path, export_data, make_config_file, ["*.missing-artifact"]
    )
    temp_root = tmp_path / "export temporary"
    install_fixed_temp_platform(monkeypatch, temp_root)

    assert main(["--config", str(config_path)]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Verification build 1 failed" in captured.err
    assert "no CPack artifacts matched" in captured.err
    assert output.is_dir()
    assert (output / "build.sh").is_file()
    assert list(temp_root.glob("conansnap verify*")) == []
