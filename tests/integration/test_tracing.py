import json
from pathlib import Path
from typing import Any

import pytest

from conansnap.conan.commands import ConanCommandRunner
from conansnap.conan.home import conan_home_session
from conansnap.config.loader import load_config
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform

pytestmark = pytest.mark.integration

RECIPE = """from conan import ConanFile
from conan.tools.env import Environment


class TraceRecipe(ConanFile):
    name = "traceprobe"
    version = "0.1"
    settings = "os", "arch", "compiler", "build_type"

    def generate(self):
        environment = Environment()
        environment.define("CONANSNAP_TEST_VALUE", "from-generate")
        environment.vars(self).save_script("customenv")

    def build(self):
        self.run(
            "/usr/bin/printf '%s' \\"$CONANSNAP_TEST_VALUE\\" > build-value.txt",
            env=["conanbuild", "customenv"],
        )
        self.run("exit 7", ignore_errors=True, env=None)

    def package(self):
        self.run("/usr/bin/printf package > package-command.txt", env=None)
"""

PROFILE = """[settings]
os=Linux
arch=x86_64
compiler=gcc
compiler.version=13
compiler.libcxx=libstdc++11
compiler.cppstd=17
build_type=Release
"""


def test_real_conan_build_and_package_are_traced(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    recipe_dir = tmp_path / "recipe"
    recipe_dir.mkdir()
    (recipe_dir / "conanfile.py").write_text(RECIPE, encoding="utf-8")
    profile = tmp_path / "config-source" / "profiles" / "default"
    profile.parent.mkdir(parents=True)
    profile.write_text(PROFILE, encoding="utf-8")
    export_data["conan_home"] = {
        "path": "./isolated-home",
        "config_install": [{"source": "./config-source", "type": "dir"}],
    }
    loaded = load_config(make_config_file(export_data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    trace_path = tmp_path / "staging" / "trace.jsonl"
    runner = ConanCommandRunner()

    with conan_home_session(loaded, layout, UnixPlatform(), runner=runner) as session:
        hook_path = session.install_tracing_hook()
        assert hook_path.is_file()
        result = runner.run_traced(
            [
                "create",
                str(recipe_dir),
                "--profile:host",
                "default",
                "--profile:build",
                "default",
            ],
            session.path,
            trace_path,
        )
        assert result.return_code == 0

    assert not hook_path.exists()
    records = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
    assert [record["phase"] for record in records] == ["build", "build", "package"]
    assert [record["sequence"] for record in records] == [1, 2, 3]

    build, ignored, package = records
    assert build["kind"] == "command"
    assert build["return_code"] == 0
    assert build["environment"]["CONANSNAP_TEST_VALUE"] == "from-generate"
    assert "traceprobe/0.1" in build["node"]["reference"]
    assert build["node"]["context"] == "host"
    assert build["node"]["package_id"]
    assert ignored["return_code"] == 7
    assert ignored["ignore_errors"] is True
    assert package["phase"] == "package"
    assert package["return_code"] == 0

    assert (Path(build["cwd"]) / "build-value.txt").read_text(encoding="utf-8") == "from-generate"
    assert (Path(package["cwd"]) / "package-command.txt").is_file()
