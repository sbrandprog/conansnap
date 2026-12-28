import json
from pathlib import Path

from conansnap.model.file_ops import FileOperation
from conansnap.model.trace import CommandOperation


class TraceRecorder:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("", encoding="utf-8")
        self._sequence = 0

    def next_operation_id(self) -> tuple[int, str]:
        self._sequence += 1
        return self._sequence, f"op-{self._sequence:08d}"

    def record(self, operation: CommandOperation | FileOperation) -> None:
        record = operation.to_record()
        serialized = json.dumps(record, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(f"{serialized}\n")
            stream.flush()
