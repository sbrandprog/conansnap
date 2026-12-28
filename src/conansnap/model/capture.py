import json
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from conansnap.model.file_ops import FileOperation
from conansnap.model.graph import NodeContext
from conansnap.model.trace import CommandOperation


@dataclass(frozen=True)
class PhaseEvent:
    event_id: str
    sequence: int
    node: NodeContext
    phase: str

    def to_record(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "sequence": self.sequence,
            "node": self.node.__dict__.copy(),
            "phase": self.phase,
        }

    @classmethod
    def from_record(cls, record: dict[str, Any]) -> "PhaseEvent":
        return cls(
            event_id=record["event_id"],
            sequence=record["sequence"],
            node=NodeContext(**record["node"]),
            phase=record["phase"],
        )


@dataclass(frozen=True)
class AdditionalGeneratedTemplate:
    node_id: str
    rule_index: int
    destination: PurePosixPath
    staging_path: Path
    source_root: str = ""
    source_role: str = "build"


@dataclass(frozen=True)
class RawCapture:
    staging_root: Path
    operations: tuple[CommandOperation | FileOperation, ...]
    phase_events: tuple[PhaseEvent, ...]
    sources: dict[str, Path]
    generated: dict[str, Path]
    graph_path: Path
    build_order_path: Path
    lockfile_path: Path
    package_aliases: dict[str, tuple[Path, ...]] = field(default_factory=dict)
    additional_generated: tuple[AdditionalGeneratedTemplate, ...] = ()

    @classmethod
    def load(cls, staging_root: Path) -> "RawCapture":
        operations_list: list[CommandOperation | FileOperation] = []
        for line in (staging_root / "trace.jsonl").read_text(encoding="utf-8").splitlines():
            if not line:
                continue
            record = json.loads(line)
            if record.get("kind") == "file":
                operations_list.append(FileOperation.from_record(record))
            else:
                operations_list.append(CommandOperation.from_record(record))
        operations = tuple(operations_list)
        phase_events = tuple(
            PhaseEvent.from_record(json.loads(line))
            for line in (staging_root / "events.jsonl").read_text(encoding="utf-8").splitlines()
            if line
        )
        sources_root = staging_root / "sources"
        generated_root = staging_root / "generated"
        sources = {path.name: path for path in sources_root.iterdir() if path.is_dir()}
        generated = {path.name: path for path in generated_root.iterdir() if path.is_dir()}
        aliases: dict[str, list[Path]] = {}
        aliases_path = staging_root / "package_aliases.jsonl"
        if aliases_path.is_file():
            for line in aliases_path.read_text(encoding="utf-8").splitlines():
                if not line:
                    continue
                record = json.loads(line)
                aliases.setdefault(record["node_id"], []).append(Path(record["package_folder"]))
        additional_generated: list[AdditionalGeneratedTemplate] = []
        additional_path = staging_root / "additional_generated.jsonl"
        if additional_path.is_file():
            for line in additional_path.read_text(encoding="utf-8").splitlines():
                if not line:
                    continue
                record = json.loads(line)
                additional_generated.append(
                    AdditionalGeneratedTemplate(
                        node_id=record["node_id"],
                        rule_index=int(record["rule_index"]),
                        destination=PurePosixPath(record["destination"]),
                        staging_path=staging_root / record["staging_file"],
                        source_root=str(record.get("source_root", "")),
                        source_role=str(record.get("source_role", "build")),
                    )
                )
        return cls(
            staging_root=staging_root,
            operations=operations,
            phase_events=phase_events,
            sources=sources,
            generated=generated,
            graph_path=staging_root / "metadata" / "graph.json",
            build_order_path=staging_root / "metadata" / "build-order.json",
            lockfile_path=staging_root / "metadata" / "conan.lock",
            package_aliases={key: tuple(value) for key, value in aliases.items()},
            additional_generated=tuple(additional_generated),
        )
