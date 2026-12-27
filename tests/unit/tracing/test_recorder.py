import json
from pathlib import Path

from conansnap.model.graph import NodeContext
from conansnap.model.trace import CommandOperation
from conansnap.tracing.recorder import TraceRecorder


def test_recorder_writes_flushed_json_lines(tmp_path: Path) -> None:
    path = tmp_path / "staging" / "trace.jsonl"
    recorder = TraceRecorder(path)
    sequence, operation_id = recorder.next_operation_id()
    operation = CommandOperation(
        operation_id=operation_id,
        sequence=sequence,
        node=NodeContext(
            reference="pkg/1.0",
            package_id="package-id",
            context="host",
            recipe_folder="/recipe",
            source_folder="/source",
            build_folder="/build",
            generators_folder="/generators",
            package_folder="/package",
        ),
        phase="build",
        command="printf value",
        cwd="/build",
        environment={"VALUE": "ä"},
        shell=True,
        scope="build",
        ignore_errors=False,
        quiet=False,
        return_code=0,
    )

    recorder.record(operation)

    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 1
    assert records[0]["kind"] == "command"
    assert records[0]["operation_id"] == "op-00000001"
    assert records[0]["node"]["reference"] == "pkg/1.0"
    assert records[0]["environment"] == {"VALUE": "ä"}
    assert records[0]["return_code"] == 0
