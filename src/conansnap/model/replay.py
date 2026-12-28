from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from conansnap.config.models import CleanupConfig
from conansnap.model.graph import NodeContext

GeneratedTextFormat = Literal["plain", "shell", "cmake", "json"]


@dataclass(frozen=True)
class SnapshotRootMapping:
    identifier: str
    original_root: Path
    snapshot_path: PurePosixPath


@dataclass(frozen=True)
class ExternalRootMapping:
    identifier: str
    original_root: Path


@dataclass(frozen=True)
class ReplayCommand:
    original_operation_id: str
    command: str
    cwd: str
    environment: dict[str, str]
    shell: bool
    scope: str
    ignore_errors: bool
    quiet: bool
    return_code: int
    cpack: bool = False
    install: bool = False


@dataclass(frozen=True)
class ReplayFileOperation:
    original_operation_id: str
    api: str
    cwd: str
    parameters: dict[str, Any]
    resolution_path: str | None = None


ReplayOperation = ReplayCommand | ReplayFileOperation


@dataclass(frozen=True)
class ReplayGeneratedFile:
    path: PurePosixPath
    format: GeneratedTextFormat


@dataclass(frozen=True)
class ReplayGeneratedEntry:
    storage_path: PurePosixPath
    destination: PurePosixPath
    root_id: str
    format: GeneratedTextFormat | None


@dataclass(frozen=True)
class ReplayNode:
    node: NodeContext
    frozen_source: Path
    generated_source: Path | None
    generated_text_files: tuple[ReplayGeneratedFile, ...]
    root_ids: dict[str, str]
    generated_files: tuple[ReplayGeneratedEntry, ...] = ()

    @property
    def identifier(self) -> str:
        return self.node.stable_id


@dataclass(frozen=True)
class ReplayPhase:
    node_id: str
    phase: str
    operations: tuple[ReplayOperation, ...]


@dataclass(frozen=True)
class ReplayPreparation:
    node_id: str
    source_root_id: str
    generators_root_id: str | None
    template_path: str | None = None
    template_cwd: str | None = None


@dataclass(frozen=True)
class ArtifactPlan:
    globs: tuple[str, ...]
    build_roots: tuple[str, ...]


@dataclass(frozen=True)
class ReplayPlan:
    derived_root: Path
    snapshot_roots: tuple[SnapshotRootMapping, ...]
    external_roots: tuple[ExternalRootMapping, ...]
    nodes: dict[str, ReplayNode]
    preparations: tuple[ReplayPreparation, ...]
    phases: tuple[ReplayPhase, ...]
    system_path: str
    artifacts: ArtifactPlan
    cleanup: CleanupConfig | None = None
