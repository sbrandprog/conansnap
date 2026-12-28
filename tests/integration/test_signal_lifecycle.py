import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

from conansnap.platforms.unix import UnixPlatform

pytestmark = pytest.mark.integration


def wait_for_ready(process: subprocess.Popen[str], ready_root: Path) -> bool:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if any(ready_root.rglob("conansnap-signal-ready")):
            return True
        if process.poll() is not None:
            return False
        time.sleep(0.05)
    return False


def wait_for_counter(process: subprocess.Popen[str], counter: Path, lines: int) -> bool:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if counter.is_file() and len(counter.read_text(encoding="utf-8").splitlines()) >= lines:
            return True
        if process.poll() is not None:
            return False
        time.sleep(0.05)
    return False


@pytest.mark.parametrize("selected_signal", [signal.SIGINT, signal.SIGTERM])
def test_signal_interrupts_export_with_cleanup(
    tmp_path: Path, selected_signal: signal.Signals
) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    project = tmp_path / "project"
    project.mkdir()
    (project / "conanfile.py").write_text(
        """
import os
from conan import ConanFile
from conan.tools.files import save


class SignalRecipe(ConanFile):
    name = "signalrecipe"
    version = "1.0"
    settings = "os", "arch", "compiler", "build_type"

    def build(self):
        save(self, os.path.join(self.build_folder, "conansnap-signal-ready"), "ready")
        self.run("sleep 60", env=None)
""",
        encoding="utf-8",
    )
    config_source = tmp_path / "conan-config"
    shutil.copytree(fixture_root / "conan_config", config_source)
    lockfile = tmp_path / "conan.lock"
    lockfile.write_text('{"version": "0.5"}\n', encoding="utf-8")
    output = tmp_path / "snapshot"
    home = tmp_path / "home"
    config_path = tmp_path / "conansnap.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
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
                    "config_install": [
                        {"source": str(config_source), "type": "dir"}
                    ],
                },
                "artifacts": {"globs": ["*.tar.gz"]},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    environment = os.environ.copy()
    source_root = Path(__file__).parents[2] / "src"
    environment["PYTHONPATH"] = os.pathsep.join(
        [str(source_root), environment.get("PYTHONPATH", "")]
    )
    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from conansnap.cli import entrypoint; entrypoint()",
            "--config",
            str(config_path),
        ],
        cwd=tmp_path,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        assert wait_for_ready(process, project), process.communicate(timeout=5)
        os.killpg(process.pid, selected_signal)
        stdout, stderr = process.communicate(timeout=30)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate(timeout=5)

    assert process.returncode == 1, (stdout, stderr)
    assert selected_signal.name in stderr
    assert stdout == ""
    assert output.is_dir()
    assert (home / "__conansnap_home__").is_file()
    assert not list(home.glob("extensions/hooks/hook_conansnap_*.py"))
    platform = UnixPlatform()
    for path in (output, home):
        lock = platform.lock_for(path)
        lock.acquire()
        lock.release()


@pytest.mark.parametrize("sleep_threshold", [1, 2])
def test_sigterm_during_verification_cleans_verify_root(
    tmp_path: Path, sleep_threshold: int
) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    project = tmp_path / "project"
    shutil.copytree(fixture_root / "projects/minimal_cmake", project)
    config_source = tmp_path / "conan-config"
    shutil.copytree(fixture_root / "conan_config", config_source)
    lockfile = tmp_path / "conan.lock"
    lockfile.write_text('{"version": "0.5"}\n', encoding="utf-8")
    external = tmp_path / "external"
    external.mkdir()
    counter = external / "counter"
    recipe = project / "conanfile.py"
    original = recipe.read_text(encoding="utf-8")
    previous = "        self.run(f'cmake --build \"{self.build_folder}\" --target package', env=None)"
    replacement = f"""        counter = {str(counter)!r}
        command = (
            f'count=0; if [ -f "{{counter}}" ]; then count=$(wc -l < "{{counter}}"); fi; '
            f'echo x >> "{{counter}}"; if [ "$count" -ge {sleep_threshold} ]; then sleep 60; fi; '
            f'cmake --build "{{self.build_folder}}" --target package'
        )
        self.run(command, env=None)"""
    assert previous in original
    recipe.write_text(original.replace(previous, replacement), encoding="utf-8")
    output = tmp_path / "snapshot"
    home = tmp_path / "home"
    config_path = tmp_path / "conansnap.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "project": {
                    "recipe": str(recipe),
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
                    "config_install": [
                        {"source": str(config_source), "type": "dir"}
                    ],
                },
                "prerequisites": {"system_roots": [str(external)]},
                "artifacts": {"globs": ["*.tar.gz"]},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    environment = os.environ.copy()
    environment["TMPDIR"] = str(temporary)
    source_root = Path(__file__).parents[2] / "src"
    environment["PYTHONPATH"] = os.pathsep.join(
        [str(source_root), environment.get("PYTHONPATH", "")]
    )
    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from conansnap.cli import entrypoint; entrypoint()",
            "--config",
            str(config_path),
        ],
        cwd=tmp_path,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        assert wait_for_counter(process, counter, sleep_threshold + 1), process.communicate(
            timeout=5
        )
        assert list(temporary.glob("conansnap verify *"))
        os.killpg(process.pid, signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=30)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate(timeout=5)

    assert process.returncode == 1, (stdout, stderr)
    assert "SIGTERM" in stderr
    assert stdout == ""
    assert output.is_dir()
    assert not list(temporary.glob("conansnap verify *"))
    assert not list(home.glob("extensions/hooks/hook_conansnap_*.py"))
    platform = UnixPlatform()
    for path in (output, home):
        lock = platform.lock_for(path)
        lock.acquire()
        lock.release()
