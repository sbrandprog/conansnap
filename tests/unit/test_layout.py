from pathlib import Path
from typing import Any

from conansnap.config.loader import load_config
from conansnap.layout import ExportLayout


def test_layout_selects_paths_without_creating_them(
    config_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded = load_config(make_config_file(config_data))
    temp_root = tmp_path / "temporary"

    layout = ExportLayout.create(loaded, temp_root=temp_root)

    assert layout.output == tmp_path / "snapshot"
    assert layout.staging == temp_root / f"conansnap-staging-{layout.export_id}"
    assert layout.conan_home == temp_root / f"conansnap-home-{layout.export_id}"
    assert layout.conan_home_is_explicit is False
    assert layout.verify_root == temp_root / f"conansnap verify {layout.export_id}"
    assert " " in str(layout.verify_root)
    assert layout.debug_base == tmp_path / "snapshot.conansnap-debug"
    assert layout.debug_root is None
    assert not temp_root.exists()
    assert not layout.output.exists()
    assert not layout.debug_base.exists()


def test_layout_uses_explicit_home_and_debug_root(
    config_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    config_data["conan_home"]["path"] = "./home"
    config_data["debug"] = {"enabled": True}
    loaded = load_config(make_config_file(config_data))

    layout = ExportLayout.create(loaded, temp_root=tmp_path / "temporary")

    assert layout.conan_home == tmp_path / "home"
    assert layout.conan_home_is_explicit is True
    assert layout.debug_root == tmp_path / "snapshot.conansnap-debug" / layout.export_id
    assert layout.verify_root.parent == layout.debug_root
    assert " " in str(layout.verify_root)
    assert not layout.debug_root.exists()
    assert not layout.verify_root.exists()


def test_different_exports_have_different_paths(
    config_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded = load_config(make_config_file(config_data))

    first = ExportLayout.create(loaded, temp_root=tmp_path / "temporary")
    second = ExportLayout.create(loaded, temp_root=tmp_path / "temporary")

    assert first.export_id != second.export_id
    assert first.staging != second.staging
    assert first.conan_home != second.conan_home
    assert first.verify_root != second.verify_root
