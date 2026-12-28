from pathlib import Path, PurePosixPath

import pytest

from conansnap.errors import ExportError
from conansnap.relocation.roots import RootRegistry


def test_longest_root_and_component_boundary(tmp_path: Path) -> None:
    outer = tmp_path / "root"
    nested = outer / "nested"
    registry = RootRegistry()
    registry.add_snapshot("outer", outer, PurePosixPath("work/outer"))
    registry.add_snapshot("nested", nested, PurePosixPath("work/nested"))

    assert registry.relocate_path(nested / "file.txt") == "@@SNAPSHOT_ROOT:nested@@/file.txt"
    assert registry.relocate_path(outer / "other.txt") == "@@SNAPSHOT_ROOT:outer@@/other.txt"
    assert registry.relocate_path(Path("relative/file.txt")) == "relative/file.txt"


def test_unknown_absolute_path_is_preserved(tmp_path: Path) -> None:
    registry = RootRegistry()
    unknown = tmp_path / "unknown" / "file"

    assert registry.relocate_path(unknown) == unknown.as_posix()


def test_forbidden_root_is_rejected(tmp_path: Path) -> None:
    registry = RootRegistry()
    registry.add_forbidden("home", tmp_path / "home")

    with pytest.raises(ExportError, match="forbidden export root"):
        registry.relocate_path(tmp_path / "home" / "cache" / "file")


def test_duplicate_snapshot_root_is_rejected(tmp_path: Path) -> None:
    registry = RootRegistry()
    root = tmp_path / "source"
    registry.add_snapshot("source", root, PurePosixPath("work/source"))

    with pytest.raises(ExportError, match="Ambiguous snapshot root"):
        registry.add_snapshot("build", root, PurePosixPath("work/build"))
