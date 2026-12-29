import json
from pathlib import Path
from typing import Any

import pytest

from conansnap.conan.metadata import (
    ConanInvocation,
    MetadataPaths,
    verify_main_source_root,
)
from conansnap.config.loader import load_config
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform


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


def test_metadata_paths_contain_only_graph_and_lockfile(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded = load_config(make_config_file(export_data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")

    paths = MetadataPaths.from_layout(layout)

    assert paths.graph == layout.staging / "metadata" / "graph.json"
    assert paths.lockfile == layout.staging / "metadata" / "conan.lock"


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


def test_graph_source_root_is_verified_within_main_project_root(tmp_path: Path) -> None:
    graph = tmp_path / "graph.json"
    main_project_root = tmp_path / "project"
    source = main_project_root / "nested"
    write_graph(graph, str(source))

    verify_main_source_root(graph, main_project_root, UnixPlatform())
    verify_main_source_root(graph, source, UnixPlatform())

    with pytest.raises(ExportError, match="outside project root"):
        verify_main_source_root(graph, tmp_path / "other", UnixPlatform())


def test_null_graph_source_root_is_deferred_to_hook(tmp_path: Path) -> None:
    graph = tmp_path / "graph.json"
    write_graph(graph, None)

    verify_main_source_root(graph, tmp_path / "configured", UnixPlatform())
