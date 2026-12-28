import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from conansnap.errors import ExportError
from conansnap.relocation.placeholders import (
    RootKind,
    external_root_placeholder,
    snapshot_placeholder,
)


@dataclass(frozen=True)
class RootDefinition:
    identifier: str
    original_root: Path
    kind: RootKind
    snapshot_path: PurePosixPath | None = None

    @property
    def placeholder(self) -> str:
        if self.kind is RootKind.SNAPSHOT:
            return snapshot_placeholder(self.identifier)
        if self.kind is RootKind.EXTERNAL:
            return external_root_placeholder(self.identifier)
        raise ExportError(f"Path belongs to a forbidden export root: {self.original_root}")

    @property
    def text_root(self) -> str:
        return self.original_root.as_posix()


@dataclass(frozen=True)
class LocatedPath:
    root: RootDefinition
    relative_path: PurePosixPath

    @property
    def value(self) -> str:
        suffix = self.relative_path.as_posix()
        if suffix == ".":
            return self.root.placeholder
        return f"{self.root.placeholder}/{suffix}"


class RootRegistry:
    def __init__(self) -> None:
        self._roots: list[RootDefinition] = []

    @property
    def roots(self) -> tuple[RootDefinition, ...]:
        return tuple(self._roots)

    def add(self, root: RootDefinition) -> None:
        existing = {root.identifier for root in self._roots}
        if root.identifier in existing:
            raise ExportError(f"Duplicate relocation root id: {root.identifier}")
        for previous in self._roots:
            if (
                previous.kind is RootKind.SNAPSHOT
                and root.kind is RootKind.SNAPSHOT
                and previous.original_root == root.original_root
            ):
                raise ExportError(
                    f"Ambiguous snapshot root {root.original_root}: "
                    f"{previous.identifier} and {root.identifier}"
                )
        self._roots.append(root)
        self._roots.sort(key=lambda item: len(item.text_root), reverse=True)

    def add_snapshot(
        self, identifier: str, original_root: Path, snapshot_path: PurePosixPath
    ) -> RootDefinition:
        root = RootDefinition(identifier, original_root, RootKind.SNAPSHOT, snapshot_path)
        self.add(root)
        return root

    def add_external(self, identifier: str, original_root: Path) -> RootDefinition:
        root = RootDefinition(identifier, original_root, RootKind.EXTERNAL)
        self.add(root)
        return root

    def add_forbidden(self, identifier: str, original_root: Path) -> RootDefinition:
        root = RootDefinition(identifier, original_root, RootKind.FORBIDDEN)
        self.add(root)
        return root

    @staticmethod
    def absolute(path: Path, cwd: Path | None = None) -> Path:
        if not path.is_absolute():
            if cwd is None:
                return Path(path.as_posix())
            path = cwd / path
        return Path(os.path.abspath(path))

    def locate(self, path: Path, cwd: Path | None = None) -> LocatedPath | None:
        absolute = self.absolute(path, cwd)
        if not absolute.is_absolute():
            return None
        for root in self._roots:
            try:
                relative = absolute.relative_to(root.original_root)
            except ValueError:
                continue
            return LocatedPath(root, PurePosixPath(relative.as_posix()))
        return None

    def relocate_path(self, path: Path) -> str:
        if not path.is_absolute():
            return path.as_posix()
        located = self.locate(path)
        if located is not None:
            return located.value
        return Path(os.path.abspath(path)).as_posix()

    def relocate_with_root(self, path: Path, cwd: Path | None = None) -> LocatedPath | None:
        return self.locate(path, cwd)
