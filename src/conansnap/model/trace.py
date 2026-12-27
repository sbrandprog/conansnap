from dataclasses import asdict, dataclass
from typing import Any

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

    def to_record(self) -> dict[str, Any]:
        record = asdict(self)
        record["kind"] = "command"
        return record
