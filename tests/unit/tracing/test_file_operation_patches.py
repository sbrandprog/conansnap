import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest

from conansnap.model.graph import NodeContext
from conansnap.tracing.preload import install_preload
from conansnap.tracing.recorder import TraceRecorder
from conansnap.tracing.state import TraceState, clear_tracing, configure_tracing


class _Output:
    def debug(self, *args: Any, **kwargs: Any) -> None:
        pass

    def warning(self, *args: Any, **kwargs: Any) -> None:
        pass

    def info(self, *args: Any, **kwargs: Any) -> None:
        pass


class _ConanFile:
    output = _Output()

    def __init__(self, root: Path) -> None:
        self.source_folder = str(root)
        self.export_sources_folder = str(root)


@pytest.fixture(autouse=True)
def _preload_and_cleanup() -> Any:
    install_preload()
    yield
    clear_tracing()


def configure(tmp_path: Path) -> tuple[TraceState, Path]:
    trace_path = tmp_path / "trace.jsonl"
    state = TraceState(TraceRecorder(trace_path))
    node = NodeContext(
        "pkg/1.0",
        "package-id",
        "host",
        str(tmp_path),
        str(tmp_path),
        str(tmp_path),
        str(tmp_path),
        str(tmp_path),
    )
    state.enter_phase(node, "build")
    configure_tracing(state)
    return state, trace_path


def records(trace_path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in trace_path.read_text(encoding="utf-8").splitlines()
        if line
    ]


def test_from_import_and_nested_calls_record_single_operations(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "one.txt").write_text("one", encoding="utf-8")
    _state, trace_path = configure(tmp_path)
    from pathlib import Path as RecipePath

    from conan.tools.files import copy, save

    recipe = _ConanFile(tmp_path)
    try:
        save(recipe, str(tmp_path / "nested" / "value.txt"), "text")
        copy(recipe, "*.txt", str(source), str(tmp_path / "destination"))
        RecipePath(tmp_path / "path.txt").write_text("content", encoding="utf-8")
        os.makedirs(tmp_path / "dirs" / "sub")
        shutil.copy2(tmp_path / "path.txt", tmp_path / "path-copy.txt")
        shutil.copytree(tmp_path / "dirs", tmp_path / "dirs-copy")
        from conan.tools.files import replace_in_file

        replace_in_file(recipe, str(tmp_path / "path.txt"), "content", "changed")
    finally:
        clear_tracing()

    items = records(trace_path)
    assert [item["api"] for item in items] == [
        "conan.save",
        "conan.copy",
        "pathlib.write_text",
        "os.makedirs",
        "shutil.copy2",
        "shutil.copytree",
        "conan.replace_in_file",
    ]
    assert all(item["kind"] == "file" for item in items)
    assert [item["sequence"] for item in items] == list(range(1, 8))
    assert items[0]["parameters"]["append"] is False
    assert items[1]["parameters"]["pattern"] == ["*.txt"]
    assert items[4]["parameters"]["follow_symlinks"] is True


def test_failed_file_operation_is_not_recorded(tmp_path: Path) -> None:
    _state, trace_path = configure(tmp_path)

    with pytest.raises(FileNotFoundError):
        os.remove(tmp_path / "missing")

    assert records(trace_path) == []


def test_unsupported_callable_forms_pass_through_without_recording(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "file.txt").write_text("data", encoding="utf-8")
    _state, trace_path = configure(tmp_path)
    destination = tmp_path / "destination"

    result = shutil.copytree(
        source,
        destination,
        ignore=lambda directory, names: [],
    )

    assert Path(result).joinpath("file.txt").is_file()
    assert records(trace_path) == []


def test_patch_records_resolved_parameters(tmp_path: Path) -> None:
    recipe = _ConanFile(tmp_path)
    target = tmp_path / "file.txt"
    target.write_text("old\n", encoding="utf-8")
    patch_file = tmp_path / "fix.patch"
    patch_file.write_text(
        "--- a/file.txt\n+++ b/file.txt\n@@ -1 +1 @@\n-old\n+new\n",
        encoding="utf-8",
    )
    _state, trace_path = configure(tmp_path)
    from conan.tools.files import patch

    patch(recipe, patch_file=str(patch_file), strip=1)

    item = records(trace_path)[0]
    assert item["api"] == "conan.patch"
    assert item["parameters"]["root"] == str(tmp_path)
    assert item["parameters"]["strip"] == 1
    assert item["parameters"]["fuzz"] is False
    assert bytes.fromhex(item["parameters"]["patch_content_hex"]).startswith(b"--- a/file.txt")
