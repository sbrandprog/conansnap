import copy
from pathlib import Path, PurePosixPath

from conansnap.model.file_ops import FileOperation
from conansnap.model.graph import NodeContext
from conansnap.relocation.placeholders import snapshot_placeholder
from conansnap.relocation.roots import RootRegistry
from conansnap.replay.file_operations import relocate_file_operation


def make_registry(tmp_path: Path) -> RootRegistry:
    registry = RootRegistry()
    registry.add_snapshot(
        "main-source",
        tmp_path / "source",
        PurePosixPath("work/main/source"),
    )
    registry.add_snapshot(
        "main-build",
        tmp_path / "build",
        PurePosixPath("work/main/build"),
    )
    return registry


def test_relocate_file_operation_paths_and_text_content(tmp_path: Path) -> None:
    node = NodeContext("main", "id", "host", str(tmp_path), str(tmp_path), str(tmp_path), str(tmp_path), str(tmp_path / "pkg"))
    registry = make_registry(tmp_path)
    operation = FileOperation(
        operation_id="op-1",
        sequence=1,
        node=node,
        phase="build",
        cwd=str(tmp_path / "build" / "sub"),
        api="pathlib.write_text",
        parameters={
            "path": str(tmp_path / "source" / "out.txt"),
            "content": f"root={tmp_path / 'build'}/bin\n",
            "content_hex": "00",
            "encoding": "utf-8",
            "errors": "strict",
            "newline": None,
        },
    )
    before = copy.deepcopy(operation)

    replay = relocate_file_operation(operation, registry)

    assert replay.cwd == f"{snapshot_placeholder('main-build')}/sub"
    assert replay.parameters["path"] == f"{snapshot_placeholder('main-source')}/out.txt"
    assert replay.parameters["content"] == f"root={snapshot_placeholder('main-build')}/bin\n"
    assert replay.parameters["content_hex"] == ""
    assert operation == before


def test_file_operation_record_round_trip(tmp_path: Path) -> None:
    node = NodeContext("main", "id", "host", None, None, None, None, None)
    operation = FileOperation(
        operation_id="op-1",
        sequence=1,
        node=node,
        phase="build",
        cwd=str(tmp_path),
        api="os.chmod",
        parameters={"path": "file.txt", "mode": 0o644, "follow_symlinks": True},
    )

    restored = FileOperation.from_record(operation.to_record())

    assert restored == operation
    assert restored.parameters["mode"] == 0o644
