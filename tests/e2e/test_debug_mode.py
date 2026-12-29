import hashlib
import shutil
from pathlib import Path
from typing import Any

import pytest

from conansnap.config.loader import load_config
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform
from conansnap.workflow import run_export

pytestmark = pytest.mark.e2e


def tree_hashes(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            result[path.relative_to(root).as_posix()] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return result


def prepare_project(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    *,
    debug: bool,
    output_name: str,
    home_name: str,
) -> tuple[Any, ExportLayout]:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    project = tmp_path / f"project-{output_name}"
    project.mkdir()
    (project / "conanfile.py").write_text(
        """
import os
from conan import ConanFile
from conan.tools.files import save


class DebugRecipe(ConanFile):
    name = "debugrecipe"
    version = "0.1"
    settings = "os", "arch", "compiler", "build_type"

    def build(self):
        save(self, os.path.join(self.build_folder, "main.txt"), "artifact\\n")
""",
        encoding="utf-8",
    )
    conan_config = tmp_path / "conan-config"
    if not conan_config.exists():
        shutil.copytree(fixture_root / "conan_config", conan_config)
    lockfile = tmp_path / "conan.lock"
    if not lockfile.exists():
        lockfile.write_text('{"version": "0.5"}\n', encoding="utf-8")
    export_data["project"] = {
        "root": f"./project-{output_name}",
    }
    export_data["output"] = f"./{output_name}"
    export_data["conan_home"] = {
        "path": f"./{home_name}",
        "config_install": [{"source": "./conan-config", "type": "dir"}],
    }
    export_data["artifacts"] = {"globs": ["*.txt"]}
    export_data["debug"] = {"enabled": debug}
    loaded = load_config(make_config_file(export_data, name=f"{output_name}.yaml"))
    temp_root = tmp_path / f"temporary-{output_name}"
    temp_root.mkdir()
    layout = ExportLayout.create(loaded, temp_root=temp_root)
    return loaded, layout


def test_debug_bundle_logs_workflow_and_does_not_change_snapshot(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    uvx_export: Any,
) -> None:
    plain_loaded, plain_layout = prepare_project(
        dict(export_data),
        make_config_file,
        tmp_path,
        debug=False,
        output_name="plain",
        home_name="home-plain",
    )
    plain_completed = uvx_export(plain_loaded.path, tmp_path)
    plain_output = plain_layout.output
    assert plain_completed.returncode == 0, (plain_completed.stdout, plain_completed.stderr)
    assert plain_completed.stdout.strip() == str(plain_output)
    assert not plain_layout.debug_base.exists()

    debug_loaded, debug_layout = prepare_project(
        dict(export_data),
        make_config_file,
        tmp_path,
        debug=True,
        output_name="debug",
        home_name="home-debug",
    )
    debug_completed = uvx_export(debug_loaded.path, tmp_path)
    debug_output = debug_layout.output
    assert debug_completed.returncode == 0, (debug_completed.stdout, debug_completed.stderr)
    assert debug_completed.stdout.strip() == str(debug_output)

    assert tree_hashes(plain_output) == tree_hashes(debug_output)
    assert not (debug_output / ".conansnap-debug").exists()
    assert not any(
        ".conansnap-debug" in name or "actions.log" in name
        for name in tree_hashes(debug_output)
    )
    debug_roots = [path for path in debug_layout.debug_base.iterdir() if path.is_dir()]
    assert len(debug_roots) == 1
    debug_root = debug_roots[0]
    assert not (debug_root / "verify work").exists()
    actions = (debug_root / "actions.log").read_text(encoding="utf-8")
    for expected in (
        "Effective configuration:",
        "Runtime versions:",
        "Export started",
        "Captured graph and lockfile from conan build",
        "Captured actual build order from conan build",
        "Starting conan-build",
        "Finished conan-build",
        "Entering phase generate",
        "Entering phase build",
        "Recorded file operation",
        "RELOCATION",
        "GENERATED",
        "CLEANUP",
        "SNAPSHOT",
        "VERIFY",
        "ARTIFACTS",
        "Export finished: status=success",
    ):
        assert expected in actions
    assert "@@SNAPSHOT_ROOT:" in actions
    assert "verify work" in actions
    assert (debug_root / "verify/run-1.log").is_file()
    assert (debug_root / "verify/run-2.log").is_file()
    command_files = list((debug_root / "commands").iterdir())
    assert any("conan-build.stdout.txt" in path.name for path in command_files)
    assert any("verify-run-1.stderr.txt" in path.name for path in command_files)


def test_debug_bundle_preserves_failed_verification_and_traceback(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    from conansnap.errors import ExportError

    loaded, layout = prepare_project(
        dict(export_data),
        make_config_file,
        tmp_path,
        debug=True,
        output_name="failed",
        home_name="home-failed",
    )
    loaded.config.artifacts.globs = ["*.missing-artifact"]

    with pytest.raises(ExportError, match="Verification build 1 failed"):
        run_export(loaded, layout, UnixPlatform())

    debug_root = layout.debug_root
    assert debug_root is not None and debug_root.is_dir()
    assert layout.verify_root.is_dir()
    assert (layout.verify_root / "snapshot").is_dir()
    assert (debug_root / "verify/run-1.log").is_file()
    assert list((debug_root / "commands").glob("*verify-run-1.stderr.txt"))
    actions = (debug_root / "actions.log").read_text(encoding="utf-8")
    assert "Preserving verification root after failure" in actions
    assert "Export finished: status=failure" in actions
    assert "Traceback:" in actions
    assert "Last action:" in actions
