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
    owner_node_id: str | None = None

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
                if (
                    previous.owner_node_id is not None
                    and root.owner_node_id is not None
                    and previous.owner_node_id != root.owner_node_id
                ):
                    continue
                raise ExportError(
                    f"Ambiguous snapshot root {root.original_root}: "
                    f"{previous.identifier} and {root.identifier}"
                )
        self._roots.append(root)
        self._roots.sort(key=lambda item: len(item.text_root), reverse=True)

    def add_snapshot(
        self,
        identifier: str,
        original_root: Path,
        snapshot_path: PurePosixPath,
        owner_node_id: str | None = None,
    ) -> RootDefinition:
        root = RootDefinition(
            identifier,
            original_root,
            RootKind.SNAPSHOT,
            snapshot_path,
            owner_node_id,
        )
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

    def roots_for(self, preferred_node_id: str | None = None) -> tuple[RootDefinition, ...]:
        if preferred_node_id is None:
            return tuple(self._roots)
        grouped: dict[Path, list[RootDefinition]] = {}
        for root in self._roots:
            if root.kind is RootKind.SNAPSHOT:
                grouped.setdefault(root.original_root, []).append(root)
        selected: set[str] = set()
        for duplicates in grouped.values():
            if len(duplicates) <= 1:
                continue
            owned = [
                root
                for root in duplicates
                if root.owner_node_id == preferred_node_id
            ]
            if owned:
                selected.update(root.identifier for root in owned)
            else:
                fallback = min(duplicates, key=lambda root: root.identifier)
                selected.add(fallback.identifier)
        excluded = {
            root.identifier
            for duplicates in grouped.values()
            if len(duplicates) > 1
            for root in duplicates
            if root.identifier not in selected
        }
        return tuple(root for root in self._roots if root.identifier not in excluded)

    def locate(
        self,
        path: Path,
        cwd: Path | None = None,
        preferred_node_id: str | None = None,
    ) -> LocatedPath | None:
        absolute = self.absolute(path, cwd)
        if not absolute.is_absolute():
            return None
        for root in self.roots_for(preferred_node_id):
            try:
                relative = absolute.relative_to(root.original_root)
            except ValueError:
                continue
            return LocatedPath(root, PurePosixPath(relative.as_posix()))
        return None

    def relocate_path(self, path: Path, preferred_node_id: str | None = None) -> str:
        if not path.is_absolute():
            return path.as_posix()
        located = self.locate(path, preferred_node_id=preferred_node_id)
        if located is not None:
            return located.value
        return Path(os.path.abspath(path)).as_posix()

    def relocate_with_root(
        self,
        path: Path,
        cwd: Path | None = None,
        preferred_node_id: str | None = None,
    ) -> LocatedPath | None:
        return self.locate(path, cwd, preferred_node_id)
