import configparser
import email.parser
import os
import shlex
import shutil
import subprocess
import sys
import tomllib
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

pytestmark = pytest.mark.e2e

REPO_ROOT = Path(__file__).parents[2]
FIXTURES = Path(__file__).parents[1] / "fixtures"


@dataclass(frozen=True)
class InstalledWheel:
    root: Path
    python: Path
    executable: Path


@dataclass(frozen=True)
class SnapshotExport:
    snapshot: Path
    tools: Path
    removed_workspace: Path


def scrubbed_environment() -> dict[str, str]:
    environment = os.environ.copy()
    for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"):
        environment.pop(name, None)
    environment["PYTHONNOUSERSITE"] = "1"
    return environment


def run_command(
    arguments: list[str],
    cwd: Path,
    *,
    environment: dict[str, str] | None = None,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        arguments,
        cwd=cwd,
        env=scrubbed_environment() if environment is None else environment,
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
        timeout=timeout,
    )


def assert_success(completed: subprocess.CompletedProcess[str]) -> None:
    assert completed.returncode == 0, (
        f"command: {completed.args}\nstdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    )


@pytest.fixture(scope="module")
def built_wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    dist = tmp_path_factory.mktemp("fresh wheel") / "dist"
    completed = run_command(
        ["uv", "build", "--wheel", "--out-dir", str(dist)],
        REPO_ROOT,
        timeout=180,
    )
    assert_success(completed)
    wheels = list(dist.glob("*.whl"))
    assert len(wheels) == 1
    return wheels[0]


@pytest.fixture(scope="module")
def installed_wheel(built_wheel: Path, tmp_path_factory: pytest.TempPathFactory) -> InstalledWheel:
    root = tmp_path_factory.mktemp("non editable install") / "venv"
    completed = run_command(
        ["uv", "venv", "--python", sys.executable, str(root)],
        REPO_ROOT,
        timeout=120,
    )
    assert_success(completed)
    python = root / "bin" / "python"
    completed = run_command(
        ["uv", "pip", "install", "--python", str(python), str(built_wheel)],
        REPO_ROOT,
        timeout=180,
    )
    assert_success(completed)
    return InstalledWheel(root=root, python=python, executable=root / "bin" / "conansnap")


def restricted_tools(root: Path) -> Path:
    tools = root / "restricted system tools"
    tools.mkdir()
    names = (
        "ar",
        "as",
        "bash",
        "c++",
        "cc",
        "chmod",
        "cmake",
        "cp",
        "cpack",
        "ctest",
        "dirname",
        "env",
        "find",
        "g++",
        "gcc",
        "ld",
        "make",
        "mkdir",
        "mv",
        "ninja",
        "nm",
        "objcopy",
        "objdump",
        "ranlib",
        "readelf",
        "rm",
        "sed",
        "sh",
        "strip",
        "tar",
        "touch",
        "uname",
    )
    for name in names:
        executable = shutil.which(name)
        if executable is not None:
            (tools / name).symlink_to(executable)
    for name in ("cmake", "cpack", "ninja", "cc"):
        assert shutil.which(name, path=str(tools)) is not None
    for name in ("python", "python3", "conan", "uv", "uvx"):
        assert shutil.which(name, path=str(tools)) is None
    return tools


@pytest.fixture(scope="module")
def installed_export(
    installed_wheel: InstalledWheel, tmp_path_factory: pytest.TempPathFactory
) -> SnapshotExport:
    root = tmp_path_factory.mktemp("installed export")
    workspace = root / "arbitrary caller"
    workspace.mkdir()
    tools = restricted_tools(root)
    project = workspace / "project with spaces"
    shutil.copytree(FIXTURES / "projects" / "minimal_cmake", project)
    shutil.copytree(FIXTURES / "conan_config", workspace / "conan-config")
    (workspace / "conan.lock").write_text('{"version": "0.5"}\n', encoding="utf-8")
    snapshot = root / "published snapshots" / "snapshot release"
    config = {
        "version": 1,
        "project": {
            "recipe": "./project with spaces/conanfile.py",
            "source_root": "./project with spaces",
        },
        "output": "../published snapshots/snapshot release",
        "conan": {
            "lockfile": "./conan.lock",
            "profiles": {"host": "default", "build": None},
        },
        "conan_home": {
            "path": "./isolated-home",
            "config_install": [{"source": "./conan-config", "type": "dir"}],
        },
        "prerequisites": {"system_roots": [str(tools)]},
        "environment": {"PATH": str(tools)},
        "artifacts": {"globs": ["*.tar.gz"]},
    }
    (workspace / "conansnap.yaml").write_text(
        yaml.safe_dump(config, sort_keys=False), encoding="utf-8"
    )

    completed = run_command([str(installed_wheel.executable)], workspace, timeout=300)
    assert_success(completed)
    assert completed.stdout.strip() == str(snapshot)
    assert snapshot.is_dir()
    shutil.rmtree(workspace)
    return SnapshotExport(snapshot=snapshot, tools=tools, removed_workspace=workspace)


def test_fresh_wheel_contains_all_runtime_resources_and_metadata(built_wheel: Path) -> None:
    source_package = REPO_ROOT / "src" / "conansnap"
    expected_modules = {
        path.relative_to(REPO_ROOT / "src").as_posix() for path in source_package.rglob("*.py")
    }
    with zipfile.ZipFile(built_wheel) as archive:
        names = set(archive.namelist())
        actual_modules = {
            name for name in names if name.startswith("conansnap/") and name.endswith(".py")
        }
        assert actual_modules == expected_modules
        required_resources = {
            "conansnap/resources/hooks/hook_conansnap.py",
            "conansnap/tracing/preload.py",
            "conansnap/resources/bash/common.sh",
            "conansnap/resources/bash/operations.sh",
            "conansnap/resources/bash/environment.sh",
            "conansnap/resources/bash/artifacts.sh",
            "conansnap/resources/bash/file_operations.sh",
        }
        assert required_resources <= names
        dist_infos = {
            name.split("/", 1)[0]
            for name in names
            if name.startswith("conansnap-") and ".dist-info/" in name
        }
        assert len(dist_infos) == 1
        dist_info = dist_infos.pop()
        metadata = email.parser.Parser().parsestr(
            archive.read(f"{dist_info}/METADATA").decode("utf-8")
        )
        entry_points = configparser.ConfigParser()
        entry_points.read_string(archive.read(f"{dist_info}/entry_points.txt").decode("utf-8"))
        assert f"{dist_info}/WHEEL" in names
        assert f"{dist_info}/RECORD" in names

    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert metadata["Name"] == "conansnap"
    assert metadata["Version"] == project["version"]
    assert metadata["Requires-Python"] == "==3.12.*"
    expected_dependencies = {
        canonicalize_name(Requirement(value).name) for value in project["dependencies"]
    }
    actual_dependencies = {
        canonicalize_name(Requirement(value).name)
        for value in metadata.get_all("Requires-Dist", [])
    }
    assert actual_dependencies == expected_dependencies
    assert entry_points["console_scripts"]["conansnap"] == "conansnap.cli:entrypoint"


def test_uvx_literal_source_tree_entry_point() -> None:
    completed = run_command(
        ["uvx", "--no-cache", "--from", ".", "conansnap", "--version"],
        REPO_ROOT,
        timeout=180,
    )

    assert_success(completed)
    assert completed.stdout.strip().startswith("conansnap ")


@pytest.mark.parametrize("source_kind", ["repository", "wheel"])
def test_uvx_absolute_entry_point_from_unrelated_cwd(
    source_kind: str, built_wheel: Path, tmp_path: Path
) -> None:
    source = REPO_ROOT if source_kind == "repository" else built_wheel
    caller = tmp_path / "unrelated caller"
    caller.mkdir()

    completed = run_command(
        ["uvx", "--no-cache", "--from", str(source.resolve()), "conansnap", "--version"],
        caller,
        timeout=180,
    )

    assert_success(completed)
    assert completed.stdout.strip().startswith("conansnap ")


def test_installed_wheel_is_non_editable_and_independent_of_source_tree(
    installed_wheel: InstalledWheel, tmp_path: Path
) -> None:
    caller = tmp_path / "unrelated installed caller"
    caller.mkdir()
    environment = scrubbed_environment()
    assert "PYTHONPATH" not in environment

    version = run_command(
        [str(installed_wheel.executable), "--version"], caller, environment=environment
    )
    imported = run_command(
        [
            str(installed_wheel.python),
            "-I",
            "-c",
            "import conansnap; print(conansnap.__file__)",
        ],
        caller,
        environment=environment,
    )

    assert_success(version)
    assert version.stdout.strip().startswith("conansnap ")
    assert_success(imported)
    imported_package = Path(imported.stdout.strip())
    assert imported_package.is_relative_to(installed_wheel.root)
    assert not imported_package.is_relative_to(REPO_ROOT)


def test_installed_wheel_performs_real_export_with_default_config(
    installed_export: SnapshotExport,
) -> None:
    assert not installed_export.removed_workspace.exists()
    assert {path.name for path in installed_export.snapshot.iterdir()} == {
        "build.sh",
        "sources",
        "generated",
    }
    script = installed_export.snapshot / "build.sh"
    script_text = script.read_text(encoding="utf-8")
    assert str(installed_export.removed_workspace) not in script_text
    assert str(REPO_ROOT) not in script_text
    assert str(installed_export.tools) in script_text
    command_lines = [
        line for line in script_text.splitlines() if line.startswith("conansnap_run_command ")
    ]
    assert len(command_lines) == 4
    for line in command_lines:
        arguments = shlex.split(line)
        assignments = dict(value.split("=", 1) for value in arguments[9:] if "=" in value)
        assert assignments["PATH"].startswith("@@SNAPSHOT_EXTERNAL_ROOT:")
    assert not (installed_export.snapshot / "work").exists()
    assert not (installed_export.snapshot / "out").exists()
    for forbidden in (
        "trace.jsonl",
        "events.jsonl",
        "actions.log",
        "debug_context.json",
        "conansnap.yaml",
        "manifest.json",
        "conan.lock",
    ):
        assert not list(installed_export.snapshot.rglob(forbidden))
    assert not list(installed_export.snapshot.rglob("*.pyc"))
    assert not list(installed_export.snapshot.rglob("__pycache__"))


def test_relative_config_and_export_error_exit_code_in_subprocess(
    installed_wheel: InstalledWheel, tmp_path: Path
) -> None:
    caller = tmp_path / "relative caller"
    config_directory = tmp_path / "configuration files"
    project = tmp_path / "broken project"
    caller.mkdir()
    config_directory.mkdir()
    project.mkdir()
    shutil.copytree(FIXTURES / "conan_config", tmp_path / "conan-config")
    (tmp_path / "conan.lock").write_text('{"version": "0.5"}\n', encoding="utf-8")
    (project / "conanfile.py").write_text(
        'raise RuntimeError("relative-config-subprocess-loaded")\n', encoding="utf-8"
    )
    config = {
        "version": 1,
        "project": {
            "recipe": "../broken project/conanfile.py",
            "source_root": "../broken project",
        },
        "output": "../unused snapshot",
        "conan": {
            "lockfile": "../conan.lock",
            "profiles": {"host": "default", "build": None},
        },
        "conan_home": {
            "path": "../relative-home",
            "config_install": [{"source": "../conan-config", "type": "dir"}],
        },
        "artifacts": {"globs": ["*.tar.gz"]},
    }
    config_path = config_directory / "export config.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    completed = run_command(
        [
            str(installed_wheel.executable),
            "--config",
            "../configuration files/export config.yaml",
        ],
        caller,
        timeout=120,
    )

    assert completed.returncode == 1, completed.stderr
    assert completed.stdout == ""
    assert "relative-config-subprocess-loaded" in completed.stderr


def test_default_and_explicit_missing_config_return_2_in_subprocess(
    installed_wheel: InstalledWheel, tmp_path: Path
) -> None:
    caller = tmp_path / "child"
    caller.mkdir()
    (tmp_path / "conansnap.yaml").write_text("not: used\n", encoding="utf-8")

    default_result = run_command([str(installed_wheel.executable)], caller)
    explicit_result = run_command(
        [str(installed_wheel.executable), "--config", "missing.yaml"], caller
    )

    assert default_result.returncode == 2
    assert str(caller / "conansnap.yaml") in default_result.stderr
    assert default_result.stdout == ""
    assert explicit_result.returncode == 2
    assert str(caller / "missing.yaml") in explicit_result.stderr
    assert explicit_result.stdout == ""


@pytest.mark.parametrize("arguments", [["--config"], ["positional.yaml"], ["--unknown"]])
def test_invalid_cli_arguments_return_2_in_subprocess(
    arguments: list[str], installed_wheel: InstalledWheel, tmp_path: Path
) -> None:
    completed = run_command([str(installed_wheel.executable), *arguments], tmp_path)

    assert completed.returncode == 2
    assert completed.stdout == ""
    assert completed.stderr


def test_relocated_snapshot_builds_without_python_conan_or_uv(
    installed_export: SnapshotExport, tmp_path: Path
) -> None:
    snapshot = tmp_path / "autonomous snapshots" / "snapshot without python"
    snapshot.parent.mkdir()
    shutil.copytree(installed_export.snapshot, snapshot)
    caller = tmp_path / "snapshot caller"
    caller.mkdir()
    runner_home = tmp_path / "runner-home"
    runner_home.mkdir()
    empty_conan_home = tmp_path / "empty-conan-home"
    empty_conan_home.mkdir()
    environment = {
        "PATH": str(installed_export.tools),
        "HOME": str(runner_home),
        "CONAN_HOME": str(empty_conan_home),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
    }
    for name in ("python", "python3", "conan", "uv", "uvx"):
        assert shutil.which(name, path=environment["PATH"]) is None

    for run_number in (1, 2):
        command = (
            ["/bin/bash", str(snapshot / "build.sh")]
            if run_number == 1
            else [str(snapshot / "build.sh")]
        )
        completed = run_command(command, caller, environment=environment, timeout=180)

        assert_success(completed)
        executable = snapshot / "out" / "install" / "bin" / "conansnap_minimal"
        assert executable.is_file()
        program = run_command([str(executable)], caller, environment=environment, timeout=30)
        assert_success(program)
        assert program.stdout.strip() == "conansnap-minimal"
        archive = snapshot / "out" / "artifact" / "conansnap-minimal.tar.gz"
        assert archive.is_file()
        assert archive.stat().st_size > 0
        assert list(empty_conan_home.iterdir()) == []
        assert not (snapshot / "out/artifact/stale.tar.gz").exists()
        if run_number == 1:
            work_main = snapshot / "work/main"
            (work_main / "stale.file").write_text("stale", encoding="utf-8")
            working_main = next(work_main.rglob("main.c"))
            working_main.write_text("corrupted", encoding="utf-8")
            (snapshot / "out/artifact/stale.tar.gz").write_text("stale", encoding="utf-8")
    assert working_main.read_text(encoding="utf-8") == (
        FIXTURES / "projects/minimal_cmake/main.c"
    ).read_text(encoding="utf-8")
    assert not (work_main / "stale.file").exists()
