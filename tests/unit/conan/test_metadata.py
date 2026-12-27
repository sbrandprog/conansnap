import json
from pathlib import Path
from typing import Any

import pytest

from conansnap.conan.metadata import (
    ConanInvocation,
    MetadataPaths,
    capture_metadata,
    verify_main_source_root,
)
from conansnap.config.loader import load_config
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform


class RecordingRunner:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], Path]] = []

    def run(self, arguments: list[str], home: Path) -> Any:
        self.calls.append((arguments, home))
        return None


def test_invocation_uses_same_profiles_options_lockfile_and_full_rebuild(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    export_data["conan"]["profiles"] = {"host": "./host-profile", "build": "build-profile"}
    export_data["conan"]["options"] = {
        "host": {"&:shared": "False"},
        "build": {"tool/*:option": "value"},
    }
    loaded = load_config(make_config_file(export_data))

    invocation = ConanInvocation.from_config(loaded.config)
    arguments = invocation.arguments()

    assert arguments[:3] == [
        str(tmp_path / "project" / "conanfile.py"),
        "--profile:host",
        str(tmp_path / "host-profile"),
    ]
    assert "--profile:build" in arguments
    assert arguments[arguments.index("--profile:build") + 1] == "build-profile"
    assert arguments[arguments.index("--lockfile") + 1] == str(tmp_path / "conan.lock")
    assert "--build=*" in arguments
    assert ["-o", "&:shared=False"] == arguments[arguments.index("-o") : arguments.index("-o") + 2]
    assert ["-o:b", "tool/*:option=value"] == arguments[
        arguments.index("-o:b") : arguments.index("-o:b") + 2
    ]


def test_metadata_commands_share_input_arguments(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded = load_config(make_config_file(export_data))
    invocation = ConanInvocation.from_config(loaded.config)
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    paths = MetadataPaths.from_layout(layout)
    runner = RecordingRunner()

    capture_metadata(invocation, runner, layout.conan_home, paths)

    assert len(runner.calls) == 2
    graph_arguments = runner.calls[0][0]
    order_arguments = runner.calls[1][0]
    assert graph_arguments[:2] == ["graph", "info"]
    assert order_arguments[:2] == ["graph", "build-order"]
    assert graph_arguments[2:-3] == invocation.arguments()
    assert order_arguments[2:-3] == invocation.arguments()
    assert graph_arguments[-2:] == ["--out-file", str(paths.graph)]
    assert order_arguments[-2:] == ["--out-file", str(paths.build_order)]


def write_graph(path: Path, source_folder: str | None) -> None:
    path.write_text(
        json.dumps(
            {
                "graph": {
                    "nodes": {
                        "0": {
                            "recipe": "Consumer",
                            "source_folder": source_folder,
                        }
                    }
                }
            }
        ),
        encoding="utf-8",
    )


def test_graph_source_root_is_verified_when_available(tmp_path: Path) -> None:
    graph = tmp_path / "graph.json"
    source = tmp_path / "source"
    write_graph(graph, str(source))

    verify_main_source_root(graph, source, UnixPlatform())

    with pytest.raises(ExportError, match="source root mismatch"):
        verify_main_source_root(graph, tmp_path / "other", UnixPlatform())


def test_null_graph_source_root_is_deferred_to_hook(tmp_path: Path) -> None:
    graph = tmp_path / "graph.json"
    write_graph(graph, None)

    verify_main_source_root(graph, tmp_path / "configured", UnixPlatform())
