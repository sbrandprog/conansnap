import shutil
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.e2e


def test_second_verification_failure_is_not_published(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    uvx_export: Any,
) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    project = tmp_path / "project with spaces"
    shutil.copytree(fixture_root / "projects/minimal_cmake", project)
    shutil.copytree(fixture_root / "conan_config", tmp_path / "conan-config")
    (tmp_path / "conan.lock").write_text('{"version": "0.5"}\n', encoding="utf-8")
    external = tmp_path / "external"
    external.mkdir()
    counter = external / "verification-counter"
    recipe = project / "conanfile.py"
    original = recipe.read_text(encoding="utf-8")
    previous = "        self.run(f'cmake --build \"{self.build_folder}\" --target package', env=None)"
    replacement = f"""        counter = {str(counter)!r}
        command = (
            f'count=0; if [ -f "{{counter}}" ]; then count=$(wc -l < "{{counter}}"); fi; '
            f'echo x >> "{{counter}}"; if [ "$count" -ge 2 ]; then exit 7; fi; '
            f'cmake --build "{{self.build_folder}}" --target package'
        )
        self.run(command, env=None)"""
    assert previous in original
    recipe.write_text(original.replace(previous, replacement), encoding="utf-8")
    export_data["project"] = {
        "recipe": "./project with spaces/conanfile.py",
        "source_root": "./project with spaces",
    }
    export_data["output"] = "./snapshot output"
    export_data["conan_home"] = {
        "path": "./isolated-home",
        "config_install": [{"source": "./conan-config", "type": "dir"}],
    }
    export_data["prerequisites"] = {"system_roots": [str(external)]}
    export_data["artifacts"] = {"globs": ["*.tar.gz"]}
    config_path = make_config_file(export_data)

    completed = uvx_export(config_path, tmp_path)

    output = tmp_path / "snapshot output"
    assert completed.returncode == 1, (completed.stdout, completed.stderr)
    assert completed.stdout == ""
    assert "Verification build 2 failed" in completed.stderr
    assert output.is_dir()
    assert (output / "build.sh").is_file()
    assert not (output / "work").exists()
    assert not (output / "out").exists()
    assert len(counter.read_text(encoding="utf-8").splitlines()) == 3
