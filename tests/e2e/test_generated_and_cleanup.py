import shutil
from pathlib import Path
from typing import Any

import pytest

from conansnap.config.loader import load_config
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform
from conansnap.workflow import run_export

pytestmark = pytest.mark.e2e


def test_additional_generated_capture_and_cleanup_workflow(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    project = tmp_path / "project"
    project.mkdir()
    (project / "conanfile.py").write_text(
        """
import os
from conan import ConanFile
from conan.tools.files import save


class CaptureMain(ConanFile):
    name = "capturemain"
    version = "0.1"
    settings = "os", "arch", "compiler", "build_type"

    def build(self):
        save(
            self,
            os.path.join(self.build_folder, "sub", ".configure-state.capture"),
            "captured\\n",
        )
        save(self, os.path.join(self.build_folder, "main.txt"), "artifact\\n")
""",
        encoding="utf-8",
    )
    (project / "README.md").write_text("docs\n", encoding="utf-8")
    (project / "docs").mkdir()
    (project / "docs" / "guide.md").write_text("guide\n", encoding="utf-8")
    (project / "LICENSE").write_text("license\n", encoding="utf-8")
    shutil.copytree(fixture_root / "conan_config", tmp_path / "conan-config")
    (tmp_path / "conan.lock").write_text('{"version": "0.5"}\n', encoding="utf-8")
    export_data["project"] = {
        "recipe": "./project/conanfile.py",
        "source_root": "./project",
    }
    export_data["output"] = "./snapshot"
    export_data["conan_home"] = {
        "path": "./isolated-home",
        "config_install": [{"source": "./conan-config", "type": "dir"}],
    }
    export_data["artifacts"] = {"globs": ["*.txt"]}
    export_data["generated_capture"] = [
        {
            "glob": "**/.configure-state.capture",
            "target_name": ".configure-state",
            "required": True,
        }
    ]
    loaded = load_config(make_config_file(export_data))
    temp_root = tmp_path / "temporary"
    temp_root.mkdir()
    layout = ExportLayout.create(loaded, temp_root=temp_root)

    output = run_export(loaded, layout, UnixPlatform())

    generated_file = output / "generated" / "main" / "sub" / ".configure-state"
    assert generated_file.read_text(encoding="utf-8") == "captured\n"
    assert not (output / "sources" / "main" / "README.md").exists()
    assert not (output / "sources" / "main" / "docs").exists()
    assert not (output / "sources" / "main" / "conanfile.py").exists()
    assert (output / "sources" / "main" / "LICENSE").is_file()
    assert not (
        output / "sources" / "main" / "sub" / ".configure-state.capture"
    ).exists()


def test_additional_generated_capture_uses_nested_build_and_generators_roots(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    project = tmp_path / "project"
    project.mkdir()
    (project / "conanfile.py").write_text(
        """
import os
from conan import ConanFile
from conan.tools.cmake import cmake_layout
from conan.tools.files import save


class CaptureLayout(ConanFile):
    name = "capturelayout"
    version = "0.1"
    settings = "os", "arch", "compiler", "build_type"

    def layout(self):
        cmake_layout(self)

    def build(self):
        save(
            self,
            os.path.join(self.build_folder, "nested", "build.capture"),
            "build-state\\n",
        )
        save(
            self,
            os.path.join(self.generators_folder, "generator.capture"),
            "generator-state\\n",
        )
        save(self, os.path.join(self.build_folder, "main.txt"), "artifact\\n")
""",
        encoding="utf-8",
    )
    shutil.copytree(fixture_root / "conan_config", tmp_path / "conan-config")
    (tmp_path / "conan.lock").write_text('{"version": "0.5"}\n', encoding="utf-8")
    export_data["project"] = {
        "recipe": "./project/conanfile.py",
        "source_root": "./project",
    }
    export_data["output"] = "./snapshot"
    export_data["conan_home"] = {
        "path": "./isolated-home",
        "config_install": [{"source": "./conan-config", "type": "dir"}],
    }
    export_data["artifacts"] = {"globs": ["*.txt"]}
    export_data["generated_capture"] = [
        {
            "glob": "nested/build.capture",
            "target_name": "build.state",
            "required": True,
        },
        {
            "glob": "generator.capture",
            "target_name": "generator.state",
            "required": True,
        },
    ]
    loaded = load_config(make_config_file(export_data))
    temp_root = tmp_path / "temporary"
    temp_root.mkdir()
    layout = ExportLayout.create(loaded, temp_root=temp_root)

    output = run_export(loaded, layout, UnixPlatform())

    assert (
        output / "generated" / "main" / "nested" / "build.state"
    ).read_text(encoding="utf-8") == "build-state\n"
    assert (
        output / "generated" / "main" / "generator.state"
    ).read_text(encoding="utf-8") == "generator-state\n"
