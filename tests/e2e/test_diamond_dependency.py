import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from conansnap.cli import main
from conansnap.conan.commands import ConanCommandRunner
from conansnap.platforms.unix import UnixPlatform

pytestmark = pytest.mark.e2e


def test_export_with_shared_tool_requires_in_diamond_graph(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    project = tmp_path / "diamond project"
    shutil.copytree(fixture_root / "projects/diamond_dependency", project)
    config_source = tmp_path / "conan-config"
    shutil.copytree(fixture_root / "conan_config", config_source)
    profile = config_source / "profiles" / "default"
    home = tmp_path / "isolated-home"
    home.mkdir()
    runner = ConanCommandRunner()
    runner.run(["config", "install", str(config_source), "--type", "dir"], home)
    for name in ("common", "tool", "liba", "libb"):
        runner.run(["export", str(project / name)], home)
    main_recipe = project / "main" / "conanfile.py"
    lockfile = tmp_path / "conan.lock"
    runner.run(
        [
            "lock",
            "create",
            str(main_recipe),
            "--profile:host",
            str(profile),
            "--profile:build",
            str(profile),
            "--lockfile-out",
            str(lockfile),
        ],
        home,
    )

    export_data["project"] = {
        "root": "./diamond project/main",
    }
    export_data["output"] = "./snapshot output"
    export_data["conan"] = {
        "lockfile": "./conan.lock",
        "profiles": {"host": str(profile), "build": None},
    }
    export_data["conan_home"] = {
        "path": "./isolated-home",
        "config_install": [{"source": "./conan-config", "type": "dir"}],
    }
    export_data["artifacts"] = {"globs": ["*.txt"]}
    config_path = make_config_file(export_data)
    temp_root = tmp_path / "temporary verify"
    temp_root.mkdir()

    class FixedTempPlatform(UnixPlatform):
        def temporary_root(self) -> Path:
            return temp_root

    monkeypatch.setattr("conansnap.cli.current_platform", lambda: FixedTempPlatform())

    assert main(["--config", str(config_path)]) == 0

    captured = capsys.readouterr()
    output = tmp_path / "snapshot output"
    assert captured.out.strip() == str(output)
    assert len(list((output / "sources").iterdir())) == 5
    assert len(list((output / "generated").iterdir())) == 5
    script = (output / "build.sh").read_text(encoding="utf-8")
    assert script.count("conansnap_prepare_node ") == 5
    graph_path = next(temp_root.glob("conansnap-staging-*/metadata/graph.json"))
    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    common_nodes = [
        node
        for node in graph["graph"]["nodes"].values()
        if isinstance(node.get("ref"), str) and node["ref"].startswith("common/1.0")
    ]
    assert len(common_nodes) == 1
    tool_nodes = [
        node
        for node in graph["graph"]["nodes"].values()
        if isinstance(node.get("ref"), str) and node["ref"].startswith("tool/1.0")
    ]
    assert len(tool_nodes) == 2
    assert len(
        {
            (node["ref"], node["package_id"], node["context"])
            for node in tool_nodes
        }
    ) == 1
