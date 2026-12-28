import json
import os
import shutil
from pathlib import Path

from conansnap.errors import ExportError
from conansnap.model.capture import PhaseEvent
from conansnap.model.graph import NodeContext
from conansnap.tracing.recorder import TraceRecorder


def ensure_no_symlinks(root: Path, description: str) -> None:
    if root.is_symlink():
        raise ExportError(f"{description} must not contain symbolic links: {root}")
    try:
        paths = sorted(root.rglob("*"))
    except OSError as exc:
        raise ExportError(f"Failed to inspect {description} {root}: {exc}") from exc
    for path in paths:
        if path.is_symlink():
            raise ExportError(f"{description} must not contain symbolic links: {path}")


class CaptureStaging:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.sources_root = self.root / "sources"
        self.generated_root = self.root / "generated"
        self.sources_root.mkdir(exist_ok=True)
        self.generated_root.mkdir(exist_ok=True)
        self.events_path = self.root / "events.jsonl"
        self.events_path.write_text("", encoding="utf-8")
        self.aliases_path = self.root / "package_aliases.jsonl"
        self.aliases_path.write_text("", encoding="utf-8")
        self.additional_generated_path = self.root / "additional_generated.jsonl"
        self.additional_generated_path.write_text("", encoding="utf-8")
        self.recorder = TraceRecorder(self.root / "trace.jsonl")
        self._event_sequence = 0
        self._captured_sources: dict[str, Path] = {}
        self._captured_generated: dict[str, Path] = {}
        self._identities: dict[str, tuple[str, str | None, str, bool]] = {}
        self._package_aliases: dict[str, set[str]] = {}

    def _register_identity(self, node: NodeContext) -> None:
        previous = self._identities.get(node.stable_id)
        if previous is not None and previous != node.identity:
            raise ExportError(
                f"Node identity collision for staging id {node.stable_id}: {node.reference}"
            )
        self._identities[node.stable_id] = node.identity

    def record_phase(self, node: NodeContext, phase: str) -> None:
        self._register_identity(node)
        self._event_sequence += 1
        event = PhaseEvent(
            event_id=f"event-{self._event_sequence:08d}",
            sequence=self._event_sequence,
            node=node,
            phase=phase,
        )
        serialized = json.dumps(event.to_record(), ensure_ascii=True, sort_keys=True)
        with self.events_path.open("a", encoding="utf-8") as stream:
            stream.write(f"{serialized}\n")
            stream.flush()

    def record_package_alias(self, node: NodeContext, package_folder: str) -> None:
        self._register_identity(node)
        folder = os.path.abspath(package_folder)
        aliases = self._package_aliases.setdefault(node.stable_id, set())
        if folder in aliases:
            return
        aliases.add(folder)
        record = {"node_id": node.stable_id, "package_folder": folder}
        serialized = json.dumps(record, ensure_ascii=True, sort_keys=True)
        with self.aliases_path.open("a", encoding="utf-8") as stream:
            stream.write(f"{serialized}\n")
            stream.flush()

    def capture_source(self, node: NodeContext) -> Path:
        self._register_identity(node)
        existing = self._captured_sources.get(node.stable_id)
        if existing is not None:
            return existing
        if node.source_folder is None:
            raise ExportError(f"Source folder is not available for node {node.reference}")
        source = Path(node.source_folder)
        if not source.is_dir():
            raise ExportError(
                f"Source folder is not a directory for node {node.reference}: {source}"
            )
        ensure_no_symlinks(source, f"Source tree for node {node.reference}")
        destination = self.sources_root / node.stable_id
        source_absolute = Path(os.path.abspath(source))
        excluded: list[Path] = []
        for folder_value in (node.build_folder, node.generators_folder, node.package_folder):
            if folder_value is None:
                continue
            folder = Path(os.path.abspath(folder_value))
            if folder != source_absolute and source_absolute in folder.parents:
                if folder not in excluded:
                    excluded.append(folder)

        def ignore_excluded(directory: str, names: list[str]) -> set[str]:
            current = Path(os.path.abspath(directory))
            ignored: set[str] = set()
            for name in names:
                candidate = Path(os.path.abspath(current / name))
                for excluded_path in excluded:
                    if candidate == excluded_path:
                        ignored.add(name)
                        break
            return ignored

        try:
            shutil.copytree(source, destination, ignore=ignore_excluded)
        except OSError as exc:
            raise ExportError(f"Failed to stage source for node {node.reference}: {exc}") from exc
        for excluded_path in excluded:
            try:
                relative = excluded_path.relative_to(source_absolute)
            except ValueError:
                continue
            parent = relative.parent
            while parent != Path("."):
                try:
                    (destination / parent).rmdir()
                except OSError:
                    break
                parent = parent.parent
        self._captured_sources[node.stable_id] = destination
        return destination

    def capture_additional_generated(self, node: NodeContext) -> None:
        self._register_identity(node)
        from conansnap.capture.generated import (
            capture_additional_generated,
            load_generated_capture_rules,
        )

        rules = load_generated_capture_rules(self.root)
        capture_additional_generated(self.root, node, rules)

    def capture_generated(self, node: NodeContext) -> Path | None:
        self._register_identity(node)
        existing = self._captured_generated.get(node.stable_id)
        if existing is not None:
            return existing
        if node.generators_folder is None:
            return None
        generated = Path(node.generators_folder)
        if not generated.exists():
            return None
        if not generated.is_dir():
            raise ExportError(
                f"Generators folder is not a directory for node {node.reference}: {generated}"
            )
        ensure_no_symlinks(generated, f"Generated tree for node {node.reference}")
        destination = self.generated_root / node.stable_id
        try:
            shutil.copytree(generated, destination)
        except OSError as exc:
            raise ExportError(
                f"Failed to stage generated files for node {node.reference}: {exc}"
            ) from exc
        self._captured_generated[node.stable_id] = destination
        return destination
