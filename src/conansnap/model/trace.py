from dataclasses import asdict, dataclass
from typing import Any

from conansnap.model.file_ops import FileOperation
from conansnap.model.graph import NodeContext


@dataclass(frozen=True)
class CommandOperation:
    operation_id: str
    sequence: int
    node: NodeContext
    phase: str
    command: str
    cwd: str
    environment: dict[str, str]
    shell: bool
    scope: str
    ignore_errors: bool
    quiet: bool
    return_code: int
    explicit_environment: tuple[str, ...] = ()

    def to_record(self) -> dict[str, Any]:
        record = asdict(self)
        record["kind"] = "command"
        return record

    @classmethod
    def from_record(cls, record: dict[str, Any]) -> "CommandOperation":
        if record.get("kind") != "command":
            raise ValueError(f"Unsupported trace operation kind: {record.get('kind')}")
        return cls(
            operation_id=record["operation_id"],
            sequence=record["sequence"],
            node=NodeContext(**record["node"]),
            phase=record["phase"],
            command=record["command"],
            cwd=record["cwd"],
            environment=dict(record["environment"]),
            shell=record["shell"],
            scope=record["scope"],
            ignore_errors=record["ignore_errors"],
            quiet=record["quiet"],
            return_code=record["return_code"],
            explicit_environment=tuple(
                str(name) for name in record.get("explicit_environment", ())
            ),
        )


TraceOperation = CommandOperation | FileOperation

__all__ = ["CommandOperation", "FileOperation", "TraceOperation"]
