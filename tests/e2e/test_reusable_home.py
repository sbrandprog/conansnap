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


def test_reusable_home_with_existing_package_aliases(tmp_path: Path) -> None:
    import shutil

    fixture_root = Path(__file__).parents[1] / "fixtures"
    config_source = tmp_path / "conan-config"
    shutil.copytree(fixture_root / "conan_config", config_source)
    profile = config_source / "profiles" / "default"
    home = tmp_path / "isolated-home"
    home.mkdir()
    runner = ConanCommandRunner()
    runner.run(["config", "install", str(config_source), "--type", "dir"], home)
    dep = tmp_path / "dep"
    dep.mkdir()
    source_counter = tmp_path / "source-invocations.txt"
    (dep / "conanfile.py").write_text(
        f"""
from conan import ConanFile
from conan.tools.files import save
import os


class DepRecipe(ConanFile):
    name = "dep"
    version = "1.0"
    settings = "os", "arch", "compiler", "build_type"

    def source(self):
        with open({str(source_counter)!r}, "a", encoding="utf-8") as stream:
            stream.write("source\\n")
        save(self, os.path.join(self.source_folder, "source-marker.txt"), "cached source")

    def package(self):
        save(self, os.path.join(self.package_folder, "lib", "dep.txt"), "dep")

    def package_info(self):
        self.cpp_info.libs = ["dep"]
""",
        encoding="utf-8",
    )
    runner.run(["export", str(dep)], home)
    main = tmp_path / "main"
    main.mkdir()
    (main / "conanfile.py").write_text(
        """
from conan import ConanFile
from conan.tools.cmake import CMakeDeps, CMakeToolchain
from conan.tools.files import save
import os


class MainRecipe(ConanFile):
    name = "main"
    version = "1.0"
    settings = "os", "arch", "compiler", "build_type"
    requires = "dep/1.0"

    def generate(self):
        CMakeToolchain(self).generate()
        CMakeDeps(self).generate()

    def build(self):
        save(self, os.path.join(self.build_folder, "main.txt"), "main")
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
    output = tmp_path / "snapshot output"
    data: dict[str, Any] = {
        "version": 1,
        "project": {"root": str(main)},
        "output": str(output),
        "conan": {
            "lockfile": str(lockfile),
            "profiles": {"host": str(profile), "build": None},
        },
        "conan_home": {
            "path": str(home),
            "config_install": [{"source": str(config_source), "type": "dir"}],
        },
        "artifacts": {"globs": ["*.txt"]},
    }
    config_path = tmp_path / "conansnap.yaml"
    config_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    for attempt in (1, 2):
        for child in list(main.iterdir()):
            if child.name != "conanfile.py":
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
        loaded = load_config(config_path)
        temp_root = tmp_path / f"temporary-{attempt}"
        temp_root.mkdir()
        layout = ExportLayout.create(loaded, temp_root=temp_root)
        result = run_export(loaded, layout, UnixPlatform())
        assert result == output
        assert not any(
            str(home) in path.read_bytes().decode("utf-8", errors="ignore")
            for path in (output / "sources").rglob("*")
            if path.is_file()
        )
        assert not any((output / "sources").glob("*/build"))

    assert source_counter.read_text(encoding="utf-8") == "source\n"
    assert any(path.name == "source-marker.txt" for path in home.rglob("*"))
