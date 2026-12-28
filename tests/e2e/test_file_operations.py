import shutil
from pathlib import Path
from typing import Any

import pytest

from conansnap.cli import main
from conansnap.platforms.unix import UnixPlatform

pytestmark = pytest.mark.e2e


def test_full_export_of_project_with_file_operations(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    project = tmp_path / "project with operations"
    shutil.copytree(fixture_root / "projects/file_operations", project)
    shutil.copytree(fixture_root / "conan_config", tmp_path / "conan-config")
    (tmp_path / "conan.lock").write_text('{"version": "0.5"}\n', encoding="utf-8")
    export_data["project"] = {
        "recipe": "./project with operations/conanfile.py",
        "source_root": "./project with operations",
    }
    export_data["output"] = "./snapshot output"
    export_data["conan_home"] = {
        "path": "./isolated-home",
        "config_install": [{"source": "./conan-config", "type": "dir"}],
    }
    export_data["artifacts"] = {"globs": ["*.tar.gz"]}
    config_path = make_config_file(export_data)
    temp_root = tmp_path / "temporary verify root"
    temp_root.mkdir()

    class FixedTempPlatform(UnixPlatform):
        def temporary_root(self) -> Path:
            return temp_root

    monkeypatch.setattr("conansnap.cli.current_platform", lambda: FixedTempPlatform())

    assert main(["--config", str(config_path)]) == 0

    captured = capsys.readouterr()
    output = tmp_path / "snapshot output"
    assert captured.out.strip() == str(output)
    assert {path.name for path in output.iterdir()} == {"build.sh", "sources", "generated"}
    assert not (output / "work").exists()
    assert not (output / "out").exists()
    assert list(temp_root.glob("conansnap verify*")) == []
