from pathlib import Path
from typing import Any

import pytest

from conansnap.conan.commands import ConanCommandRunner
from conansnap.conan.home import conan_home_session
from conansnap.config.loader import load_config
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform

pytestmark = pytest.mark.integration


def test_real_conan_cleanup_removes_build_results_and_preserves_packages_on_reuse(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    config_source = tmp_path / "config-source"
    profile = config_source / "profiles" / "default"
    profile.parent.mkdir(parents=True)
    profile.write_text("[settings]\narch=x86_64\nos=Linux\n", encoding="utf-8")
    recipe = tmp_path / "dependency"
    recipe.mkdir()
    (recipe / "conanfile.py").write_text(
        """from conan import ConanFile
from conan.tools.files import save
import os


class Dependency(ConanFile):
    name = "stage13dep"
    version = "1.0"

    def build(self):
        save(self, os.path.join(self.build_folder, "build-result.txt"), "build")

    def package(self):
        save(self, os.path.join(self.package_folder, "package-result.txt"), "package")
""",
        encoding="utf-8",
    )
    export_data["conan_home"] = {
        "path": "./isolated-home",
        "config_install": [{"source": "./config-source", "type": "dir"}],
    }
    loaded = load_config(make_config_file(export_data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    runner = ConanCommandRunner()

    with conan_home_session(loaded, layout, UnixPlatform(), runner=runner) as session:
        runner.run(["create", str(recipe)], session.path)
        build_result = next(session.path.rglob("build-result.txt"))
        package_result = next(session.path.rglob("package-result.txt"))
        assert build_result.is_file()
        assert package_result.is_file()
        session.register_build_results(layout.staging)

    assert not build_result.exists()
    assert package_result.read_text(encoding="utf-8") == "package"
    assert session.marker.is_file()
    assert (session.path / "profiles" / "default").is_file()

    with conan_home_session(loaded, layout, UnixPlatform(), runner=runner) as reused:
        assert reused.initialized_now is False
        assert package_result.read_text(encoding="utf-8") == "package"
        assert reused.marker.is_file()
