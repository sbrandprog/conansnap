import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
import yaml

from conansnap.platforms.unix import UnixPlatform

pytestmark = pytest.mark.integration


def start_export(config: Path, cwd: Path, environment: dict[str, str]) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from conansnap.cli import entrypoint; entrypoint()",
            "--config",
            str(config),
        ],
        cwd=cwd,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )


def stop_export(process: subprocess.Popen[str]) -> tuple[str, str]:
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)
    try:
        return process.communicate(timeout=30)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate(timeout=5)


def wait_for_build(process: subprocess.Popen[str], project: Path) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if (project / "conansnap-concurrent-ready").exists():
            return
        if process.poll() is not None:
            stdout, stderr = process.communicate(timeout=5)
            raise AssertionError((stdout, stderr))
        time.sleep(0.05)
    raise AssertionError("Timed out waiting for the first export build")


@pytest.mark.parametrize("same_output", [True, False])
def test_concurrent_exports_preserve_lock_boundaries(
    tmp_path: Path, same_output: bool
) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    project = tmp_path / "project"
    project.mkdir()
    (project / "conanfile.py").write_text(
        """
import os
from conan import ConanFile
from conan.tools.files import save


class ConcurrentRecipe(ConanFile):
    name = "concurrentrecipe"
    version = "1.0"
    settings = "os", "arch", "compiler", "build_type"

    def build(self):
        save(self, os.path.join(self.build_folder, "conansnap-concurrent-ready"), "ready")
        self.run("sleep 60", env=None)
""",
        encoding="utf-8",
    )
    config_source = tmp_path / "conan-config"
    shutil.copytree(fixture_root / "conan_config", config_source)
    lockfile = tmp_path / "conan.lock"
    lockfile.write_text('{"version": "0.5"}\n', encoding="utf-8")
    first_home = tmp_path / "home-one"
    second_home = first_home if not same_output else tmp_path / "home-two"
    first_output = tmp_path / "snapshot-one"
    second_output = first_output if same_output else tmp_path / "snapshot-two"

    def write_config(name: str, output: Path, home: Path) -> Path:
        data: dict[str, Any] = {
            "version": 1,
            "project": {
                "recipe": str(project / "conanfile.py"),
                "source_root": str(project),
            },
            "output": str(output),
            "conan": {
                "lockfile": str(lockfile),
                "profiles": {
                    "host": str(config_source / "profiles" / "default"),
                    "build": None,
                },
            },
            "conan_home": {
                "path": str(home),
                "config_install": [{"source": str(config_source), "type": "dir"}],
            },
            "artifacts": {"globs": ["*.tar.gz"]},
        }
        path = tmp_path / name
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return path

    first_config = write_config("first.yaml", first_output, first_home)
    second_config = write_config("second.yaml", second_output, second_home)
    environment = os.environ.copy()
    source_root = Path(__file__).parents[2] / "src"
    environment["PYTHONPATH"] = os.pathsep.join(
        [str(source_root), environment.get("PYTHONPATH", "")]
    )
    first = start_export(first_config, tmp_path, environment)
    second: subprocess.Popen[str] | None = None
    try:
        wait_for_build(first, project)
        sentinel = first_output / "sentinel"
        sentinel.write_text("keep", encoding="utf-8")
        second = start_export(second_config, tmp_path, environment)
        second_stdout, second_stderr = second.communicate(timeout=30)
        assert second.returncode == 1, (second_stdout, second_stderr)
        assert "Failed to acquire lock" in second_stderr
        assert sentinel.read_text(encoding="utf-8") == "keep"
        if same_output:
            assert not second_home.exists()
        else:
            assert second_output.is_dir()
            assert list(second_output.iterdir()) == []
    finally:
        if second is not None and second.poll() is None:
            stop_export(second)
        first_stdout, first_stderr = stop_export(first)

    assert first.returncode == 1, (first_stdout, first_stderr)
    platform = UnixPlatform()
    for path in {first_output, second_output, first_home, second_home}:
        if path == second_home and same_output:
            continue
        lock = platform.lock_for(path)
        lock.acquire()
        lock.release()
