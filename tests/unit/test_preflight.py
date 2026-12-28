from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from conansnap.config.loader import load_config
from conansnap.errors import PreflightError
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform
from conansnap.preflight import validate_preflight


def make_layout(loaded: Any, tmp_path: Path) -> ExportLayout:
    return ExportLayout.create(loaded, temp_root=tmp_path / "automatic")


def test_valid_preflight_returns_canonical_paths(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded = load_config(make_config_file(export_data))
    layout = make_layout(loaded, tmp_path)
    user_home = tmp_path / "user-home"

    result = validate_preflight(loaded, layout, UnixPlatform(), user_home=user_home)

    assert result.output == layout.output
    assert result.conan_home == layout.conan_home
    assert result.user_conan_home == user_home
    assert loaded.path in result.protected_paths
    assert layout.staging in result.protected_paths
    assert layout.verify_root in result.protected_paths


@pytest.mark.parametrize("output", ["./project/snapshot", "./project", "."])
def test_output_cannot_overlap_project_or_configuration(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    output: str,
) -> None:
    export_data["output"] = output
    loaded = load_config(make_config_file(export_data))
    layout = make_layout(loaded, tmp_path)

    with pytest.raises(PreflightError, match="overlaps protected path"):
        validate_preflight(loaded, layout, UnixPlatform(), user_home=tmp_path / "user-home")


def test_output_cannot_be_filesystem_root(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    export_data["output"] = "/"
    loaded = load_config(make_config_file(export_data))
    layout = make_layout(loaded, tmp_path)

    with pytest.raises(PreflightError, match="filesystem root"):
        validate_preflight(loaded, layout, UnixPlatform(), user_home=tmp_path / "user-home")


@pytest.mark.parametrize("home_path", ["./user-home", "./user-home/nested"])
def test_isolated_home_cannot_overlap_user_home(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    home_path: str,
) -> None:
    export_data["conan_home"]["path"] = home_path
    loaded = load_config(make_config_file(export_data))
    layout = make_layout(loaded, tmp_path)

    with pytest.raises(PreflightError, match="overlaps user CONAN_HOME"):
        validate_preflight(loaded, layout, UnixPlatform(), user_home=tmp_path / "user-home")


def test_explicit_profile_file_is_protected(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    export_data["conan"]["profiles"]["host"] = "./profiles/host"
    export_data["output"] = "./profiles"
    loaded = load_config(make_config_file(export_data))
    layout = make_layout(loaded, tmp_path)

    with pytest.raises(PreflightError, match="overlaps protected path"):
        validate_preflight(loaded, layout, UnixPlatform(), user_home=tmp_path / "user-home")


def test_staging_is_protected_from_output(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded = load_config(make_config_file(export_data))
    layout = make_layout(loaded, tmp_path)
    layout = replace(layout, staging=layout.output / "staging")

    with pytest.raises(PreflightError, match="overlaps protected path"):
        validate_preflight(loaded, layout, UnixPlatform(), user_home=tmp_path / "user-home")


def test_debug_directory_cannot_overlap_source_root(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    export_data["project"] = {
        "recipe": "./output/snapshot.conansnap-debug/conanfile.py",
        "source_root": "./output/snapshot.conansnap-debug",
    }
    export_data["debug"] = {"enabled": True}
    loaded = load_config(make_config_file(export_data))
    layout = make_layout(loaded, tmp_path)

    with pytest.raises(PreflightError, match="Debug path"):
        validate_preflight(loaded, layout, UnixPlatform(), user_home=tmp_path / "user-home")


def test_verification_root_cannot_be_inside_source_root(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded = load_config(make_config_file(export_data))
    layout = make_layout(loaded, tmp_path)
    layout = replace(layout, verify_root=Path(str(loaded.config.project.source_root)) / "verify")

    with pytest.raises(PreflightError, match="Verification root"):
        validate_preflight(loaded, layout, UnixPlatform(), user_home=tmp_path / "user-home")


def test_debug_directory_cannot_overlap_home_or_staging(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    export_data["debug"] = {"enabled": True}
    loaded = load_config(make_config_file(export_data))
    layout = make_layout(loaded, tmp_path)

    for debug_base in (
        layout.conan_home,
        layout.conan_home / "nested",
        layout.staging,
        layout.staging / "nested",
    ):
        broken = replace(
            layout,
            debug_base=debug_base,
            debug_root=debug_base / layout.export_id,
            verify_root=debug_base / layout.export_id / "verify work",
        )
        with pytest.raises(PreflightError, match="Debug path"):
            validate_preflight(
                loaded, broken, UnixPlatform(), user_home=tmp_path / "user-home"
            )


def test_output_cannot_overlap_debug_base(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    export_data["debug"] = {"enabled": True}
    loaded = load_config(make_config_file(export_data))
    layout = make_layout(loaded, tmp_path)
    broken = replace(layout, output=layout.debug_base)

    with pytest.raises(PreflightError, match="overlaps protected path"):
        validate_preflight(
            loaded, broken, UnixPlatform(), user_home=tmp_path / "user-home"
        )


def test_local_git_config_source_is_protected(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    export_data["conan_home"]["config_install"] = [{"source": "./config-repository", "type": "git"}]
    export_data["output"] = "./config-repository/snapshot"
    loaded = load_config(make_config_file(export_data))
    layout = make_layout(loaded, tmp_path)

    with pytest.raises(PreflightError, match="overlaps protected path"):
        validate_preflight(loaded, layout, UnixPlatform(), user_home=tmp_path / "user-home")
