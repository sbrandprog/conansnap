import re
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from conansnap.conan.commands import ConanCommandRunner

pytestmark = pytest.mark.e2e


def stage13_source_node(output: Path, marker: str) -> str:
    matches = [
        path.relative_to(output / "sources").parts[0]
        for path in (output / "sources").glob(f"*/{marker}")
        if path.is_file()
    ]
    assert len(matches) == 1
    return matches[0]


def test_stage13_real_graph_two_verification_builds(tmp_path: Path, uvx_export: Any) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    project = tmp_path / "stage13 graph project"
    shutil.copytree(fixture_root / "projects/stage13_real_graph", project)
    config_source = tmp_path / "conan-config"
    shutil.copytree(fixture_root / "conan_config", config_source)
    profile = config_source / "profiles" / "default"
    home = tmp_path / "isolated-home"
    home.mkdir()
    runner = ConanCommandRunner()
    runner.run(["config", "install", str(config_source), "--type", "dir"], home)
    for package in ("external_shell", "header", "package_only", "codegen"):
        runner.run(["export", str(project / package)], home)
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
    data = {
        "version": 1,
        "project": {"recipe": str(main_recipe), "source_root": str(project / "main")},
        "output": str(tmp_path / "snapshot output"),
        "conan": {
            "lockfile": str(lockfile),
            "profiles": {"host": str(profile), "build": None},
        },
        "conan_home": {
            "path": str(home),
            "config_install": [{"source": str(config_source), "type": "dir"}],
        },
        "external_tools": {"exclude": ["stage13customsh"]},
        "artifacts": {"globs": ["*.tar.gz"]},
        "debug": {"enabled": True},
    }
    config_path = tmp_path / "conansnap.yaml"
    config_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    completed = uvx_export(config_path, tmp_path)

    output = tmp_path / "snapshot output"
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    assert completed.stdout.strip() == str(output)
    assert {path.name for path in output.iterdir()} == {"build.sh", "sources", "generated"}
    main_node = stage13_source_node(output, "stage13_main.c")
    header_node = stage13_source_node(output, "include/stage13_header.h")
    package_only_node = stage13_source_node(
        output, "include/stage13_package_only.h"
    )
    codegen_node = stage13_source_node(output, "stage13_codegen.c")
    source_nodes = {path.name for path in (output / "sources").iterdir() if path.is_dir()}
    assert main_node == "main"
    assert source_nodes == {main_node, header_node, package_only_node, codegen_node}
    assert len(source_nodes) == 4
    for node in (header_node, package_only_node, codegen_node):
        assert re.fullmatch(r"node-[0-9a-f]{20}", node)
        assert (output / "generated" / node).is_dir() or node == header_node
        assert f"work/{node}/package" in (output / "build.sh").read_text(encoding="utf-8")
    assert not list(output.rglob("stage13_external_only.txt"))
    script = (output / "build.sh").read_text(encoding="utf-8")
    assert str(home) not in script
    assert re.search(
        rf"@@SNAPSHOT_ROOT:{re.escape(codegen_node)}[^@]*@@/bin/stage13_codegen",
        script,
    )
    assert re.search(r'"?sh"? -c ', script)
    main_generated = "\n".join(
        path.read_bytes().decode("utf-8", errors="ignore")
        for path in (output / "generated" / "main").rglob("*")
        if path.is_file()
    )
    assert header_node in main_generated
    assert package_only_node in main_generated
    debug_base = tmp_path / "snapshot output.conansnap-debug"
    debug_roots = [path for path in debug_base.iterdir() if path.is_dir()]
    assert len(debug_roots) == 1
    debug_root = debug_roots[0]
    for run_number in (1, 2):
        verification = (debug_root / "verify" / f"run-{run_number}.log").read_text(
            encoding="utf-8"
        )
        assert f"Verification build {run_number}" in verification
        assert "return_code: 0" in verification
        assert "stage13-graph:38" in verification
    assert not (debug_root / "verify work").exists()
    assert not (output / "work").exists()
    assert not (output / "out").exists()
