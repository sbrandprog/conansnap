import shutil
from pathlib import Path
from typing import Any

import pytest

from conansnap.conan.commands import ConanCommandRunner

pytestmark = pytest.mark.e2e


def test_stage13_cleanup_rules_allowlist_and_overrides_are_tree_scoped(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    uvx_export: Any,
) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    project = tmp_path / "cleanup project"
    shutil.copytree(fixture_root / "projects/stage13_cleanup_selectors", project)
    main_project = project / "main"
    dependency_project = project / "dependency"
    (main_project / "empty-allow").mkdir()
    (dependency_project / "empty-drop").mkdir()
    config_source = tmp_path / "conan-config"
    shutil.copytree(fixture_root / "conan_config", config_source)
    profile = config_source / "profiles/default"
    home = tmp_path / "isolated-home"
    home.mkdir()
    runner = ConanCommandRunner()
    runner.run(["config", "install", str(config_source), "--type", "dir"], home)
    runner.run(["export", str(dependency_project)], home)
    lockfile = tmp_path / "conan.lock"
    runner.run(
        [
            "lock",
            "create",
            str(main_project / "conanfile.py"),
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
        "recipe": "./cleanup project/main/conanfile.py",
        "source_root": "./cleanup project/main",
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
    export_data["artifacts"] = {"globs": ["*.tar.gz"]}
    global_rules = [
        {"glob": "**/*.tmp"},
        {"regex": r"(^|/)global-regex\.log$"},
    ]
    export_data["cleanup"] = {
        "rules": global_rules,
        "allowlist": ["allowed.tmp"],
        "overrides": [
            {
                "select": {"main": True},
                "settings": {
                    "rules": [*global_rules, {"glob": "main-only.delete"}],
                    "allowlist": ["allowed.tmp", "empty-allow"],
                },
            },
            {
                "select": {
                    "package": "stage13cleanupdep",
                    "version": "1.0",
                    "context": "host",
                },
                "settings": {
                    "builtins": {"docs": {"enabled": False}},
                    "allowlist": ["dep-allowed.tmp"],
                },
            },
        ],
    }
    export_data["debug"] = {"enabled": True}
    config_path = make_config_file(export_data)
    completed = uvx_export(config_path, tmp_path)
    output = tmp_path / "snapshot output"

    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    assert completed.stdout.strip() == str(output)
    debug_base = tmp_path / "snapshot output.conansnap-debug"
    debug_roots = [path for path in debug_base.iterdir() if path.is_dir()]
    assert len(debug_roots) == 1
    for run_number in (1, 2):
        verification = (debug_roots[0] / "verify" / f"run-{run_number}.log").read_text(
            encoding="utf-8"
        )
        assert "return_code: 0" in verification
    main = output / "sources/main"
    dependency_candidates = [
        path
        for path in (output / "sources").iterdir()
        if path.is_dir() and (path / "dep-identity.txt").is_file()
    ]
    assert len(dependency_candidates) == 1
    dependency = dependency_candidates[0]
    for root in (main, dependency):
        assert not (root / "delete.tmp").exists()
        assert not (root / "nested/drop.tmp").exists()
        assert not (root / "global-regex.log").exists()
        assert not (root / "conanfile.py").exists()
    assert (main / "main-identity.txt").is_file()
    assert (main / "allowed.tmp").is_file()
    assert not (main / "dep-allowed.tmp").exists()
    assert not (main / "main-only.delete").exists()
    assert not (main / "README.md").exists()
    assert (main / "empty-allow").is_dir()
    assert (dependency / "dep-identity.txt").is_file()
    assert not (dependency / "allowed.tmp").exists()
    assert (dependency / "dep-allowed.tmp").is_file()
    assert (dependency / "main-only.delete").is_file()
    assert (dependency / "README.md").is_file()
    assert not (dependency / "empty-drop").exists()
    assert not (output / "work").exists()
    assert not (output / "out").exists()
