import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from conansnap.conan.commands import ConanCommandRunner
from conansnap.config.loader import load_config
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform
from conansnap.workflow import run_export

pytestmark = pytest.mark.e2e


def test_builtin_cmake_and_ninja_tool_packages_are_excluded(tmp_path: Path) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    config_source = tmp_path / "conan-config"
    shutil.copytree(fixture_root / "conan_config", config_source)
    profile = config_source / "profiles" / "default"
    home = tmp_path / "isolated-home"
    home.mkdir()
    runner = ConanCommandRunner()
    runner.run(["config", "install", str(config_source), "--type", "dir"], home)
    for tool in ("cmake", "ninja"):
        recipe_dir = tmp_path / tool
        recipe_dir.mkdir()
        (recipe_dir / "conanfile.py").write_text(
            f"""
import os
from conan import ConanFile
from conan.tools.files import save


class ToolRecipe(ConanFile):
    name = "{tool}"
    version = "1.0"
    package_type = "application"
    settings = "os", "arch", "compiler", "build_type"

    def package(self):
        bin_dir = os.path.join(self.package_folder, "bin")
        save(self, os.path.join(bin_dir, "{tool}"), "#!/bin/sh\\necho fake {tool}\\n")
        os.chmod(os.path.join(bin_dir, "{tool}"), 0o755)

    def package_info(self):
        self.buildenv_info.prepend_path(
            "PATH", os.path.join(self.package_folder, "bin")
        )
""",
            encoding="utf-8",
        )
        runner.run(["export", str(recipe_dir)], home)
    main = tmp_path / "main"
    main.mkdir()
    (main / "conanfile.py").write_text(
        """
import os
from conan import ConanFile
from conan.tools.env import VirtualBuildEnv
from conan.tools.files import save


class MainRecipe(ConanFile):
    name = "main"
    version = "1.0"
    settings = "os", "arch", "compiler", "build_type"
    tool_requires = "cmake/1.0", "ninja/1.0"

    def generate(self):
        VirtualBuildEnv(self).generate()

    def build(self):
        cmake = os.path.join(
            self.dependencies.build["cmake"].package_folder, "bin", "cmake"
        )
        ninja = os.path.join(
            self.dependencies.build["ninja"].package_folder, "bin", "ninja"
        )
        self.run(f'"{cmake}" --version && "{ninja}" --version', env="conanbuild")
        save(self, os.path.join(self.build_folder, "main.tar.gz"), "artifact")
""",
        encoding="utf-8",
    )
    lockfile = tmp_path / "conan.lock"
    runner.run(
        [
            "lock",
            "create",
            str(main / "conanfile.py"),
            "--profile:host",
            str(profile),
            "--profile:build",
            str(profile),
            "--lockfile-out",
            str(lockfile),
        ],
        home,
    )
    output = tmp_path / "snapshot"
    data: dict[str, Any] = {
        "version": 1,
        "project": {"recipe": str(main / "conanfile.py"), "source_root": str(main)},
        "output": str(output),
        "conan": {
            "lockfile": str(lockfile),
            "profiles": {"host": str(profile), "build": None},
        },
        "conan_home": {
            "path": str(home),
            "config_install": [{"source": str(config_source), "type": "dir"}],
        },
        "artifacts": {"globs": ["*.tar.gz"]},
    }
    config_path = tmp_path / "conansnap.yaml"
    config_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    temp_root = tmp_path / "temporary"
    temp_root.mkdir()
    loaded = load_config(config_path)
    layout = ExportLayout.create(loaded, temp_root=temp_root)

    result = run_export(loaded, layout, UnixPlatform())

    assert result == output
    assert [path.name for path in (output / "sources").iterdir()] == ["main"]
    assert [path.name for path in (output / "generated").iterdir()] == ["main"]
    for root_name in ("sources", "generated"):
        for path in (output / root_name).rglob("*"):
            if path.is_file():
                text = path.read_bytes().decode("utf-8", errors="ignore")
                assert str(home) not in text
    script = (output / "build.sh").read_text(encoding="utf-8")
    assert str(home) not in script
