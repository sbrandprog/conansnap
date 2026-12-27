import json
import shutil
from pathlib import Path

from conansnap.errors import ExportError
from conansnap.model.capture import PhaseEvent
from conansnap.model.graph import NodeContext
from conansnap.tracing.recorder import TraceRecorder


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
        self.recorder = TraceRecorder(self.root / "trace.jsonl")
        self._event_sequence = 0
        self._captured_sources: dict[str, Path] = {}
        self._captured_generated: dict[str, Path] = {}
        self._identities: dict[str, tuple[str, str | None, str, bool]] = {}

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
        destination = self.sources_root / node.stable_id
        try:
            shutil.copytree(source, destination, symlinks=True)
        except OSError as exc:
            raise ExportError(f"Failed to stage source for node {node.reference}: {exc}") from exc
        self._captured_sources[node.stable_id] = destination
        return destination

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
        destination = self.generated_root / node.stable_id
        try:
            shutil.copytree(generated, destination, symlinks=True)
        except OSError as exc:
            raise ExportError(
                f"Failed to stage generated files for node {node.reference}: {exc}"
            ) from exc
        self._captured_generated[node.stable_id] = destination
        return destination
