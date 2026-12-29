import json
from pathlib import Path

import pytest

from conansnap.conan.metadata import (
    parse_graph_metadata,
    validate_capture_graph,
)
from conansnap.errors import ExportError
from conansnap.model.capture import PhaseEvent, RawCapture
from conansnap.model.graph import NodeContext, NodeKey


def write_graph(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "graph": {
                    "nodes": {
                        "0": {
                            "id": "0",
                            "recipe": "Consumer",
                            "ref": "main/1.0",
                            "package_id": "main-package",
                            "context": "host",
                            "dependencies": {"1": {"ref": "liba/1.0"}},
                        },
                        "1": {
                            "id": "1",
                            "recipe": "Cache",
                            "ref": "liba/1.0#rev",
                            "package_id": "lib-package",
                            "context": "host",
                            "binary": "Build",
                            "dependencies": {"2": {"ref": "libb/1.0"}},
                        },
                        "2": {
                            "id": "2",
                            "recipe": "Cache",
                            "ref": "libb/1.0#revb",
                            "package_id": "libb-package",
                            "context": "build",
                            "binary": "Build",
                            "dependencies": {},
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )


def make_node(
    reference: str,
    package_id: str | None,
    context: str,
    consumer: bool = False,
) -> NodeContext:
    return NodeContext(
        reference=reference,
        package_id=package_id,
        context=context,
        recipe_folder=None,
        source_folder=None,
        build_folder=None,
        generators_folder=None,
        package_folder=None,
        consumer=consumer,
    )


def make_capture(tmp_path: Path, nodes: list[NodeContext]) -> RawCapture:
    events = tuple(
        PhaseEvent(f"event-{index}", index, node, "build")
        for index, node in enumerate(nodes, start=1)
    )
    return RawCapture(
        staging_root=tmp_path,
        operations=(),
        phase_events=events,
        sources={},
        generated={},
        graph_path=tmp_path / "graph.json",
        lockfile_path=tmp_path / "conan.lock",
    )


def test_graph_metadata_is_parsed_and_validated(tmp_path: Path) -> None:
    graph_path = tmp_path / "graph.json"
    write_graph(graph_path)

    graph = parse_graph_metadata(graph_path)
    capture = make_capture(
        tmp_path,
        [
            make_node("main/1.0", "main-package", "host", consumer=True),
            make_node("liba/1.0#rev", "lib-package", "host"),
            make_node("libb/1.0#revb", "libb-package", "build"),
        ],
    )

    validate_capture_graph(graph, capture)

    assert graph.consumer is not None
    assert graph.consumer.node_id == "0"
    assert len(graph.nodes_by_key) == 2
    assert sum(1 for node in graph.nodes_by_key.values() if node.requires_steps) == 2


def test_graph_requires_captured_node(tmp_path: Path) -> None:
    graph_path = tmp_path / "graph.json"
    write_graph(graph_path)

    graph = parse_graph_metadata(graph_path)
    capture = make_capture(
        tmp_path,
        [
            make_node("main/1.0", "main-package", "host", consumer=True),
            make_node("liba/1.0#rev", "lib-package", "host"),
        ],
    )

    with pytest.raises(ExportError, match="Conan graph requires a node that was not captured"):
        validate_capture_graph(graph, capture)


def test_unknown_captured_node_is_rejected(tmp_path: Path) -> None:
    graph_path = tmp_path / "graph.json"
    write_graph(graph_path)
    graph = parse_graph_metadata(graph_path)
    capture = make_capture(
        tmp_path,
        [
            make_node("main/1.0", "main-package", "host", consumer=True),
            make_node("liba/1.0#rev", "lib-package", "host"),
            make_node("libb/1.0#revb", "libb-package", "build"),
            make_node("other/1.0#rev", "other-package", "host"),
        ],
    )

    with pytest.raises(ExportError, match="not present in Conan graph metadata"):
        validate_capture_graph(graph, capture)


def test_root_schema_and_editable_dependency_are_supported(tmp_path: Path) -> None:
    graph_path = tmp_path / "graph.json"
    graph_path.write_text(
        json.dumps(
            {
                "graph": {
                    "root": {"0": "edmain/1.0"},
                    "nodes": {
                        "0": {
                            "id": "0",
                            "recipe": "Editable",
                            "ref": "edmain/1.0",
                            "package_id": "main-package",
                            "context": "host",
                            "dependencies": {"1": {"ref": "editable/1.0"}},
                        },
                        "1": {
                            "id": "1",
                            "recipe": "Editable",
                            "ref": "editable/1.0#rev",
                            "package_id": "editable-package",
                            "context": "host",
                            "binary": "Build",
                            "dependencies": {},
                        },
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    graph = parse_graph_metadata(graph_path)
    capture = make_capture(
        tmp_path,
        [
            make_node("edmain/1.0", "main-package", "host", consumer=True),
            make_node("editable/1.0#rev", "editable-package", "host"),
        ],
    )

    validate_capture_graph(graph, capture)

    assert graph.consumer is not None
    assert graph.consumer.node_id == "0"
    assert len(graph.nodes_by_key) == 1


def test_skipped_dependency_may_be_absent_from_capture(tmp_path: Path) -> None:
    graph_path = tmp_path / "graph.json"
    graph_path.write_text(
        json.dumps(
            {
                "graph": {
                    "root": {"0": "main/1.0"},
                    "nodes": {
                        "0": {
                            "id": "0",
                            "recipe": "Consumer",
                            "ref": "main/1.0",
                            "package_id": "main-package",
                            "context": "host",
                            "dependencies": {"1": {"ref": "lib/1.0", "skip": True}},
                        },
                        "1": {
                            "id": "1",
                            "recipe": "Cache",
                            "ref": "lib/1.0#rev",
                            "package_id": "lib-package",
                            "context": "host",
                            "binary": "Skip",
                            "dependencies": {},
                        },
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    graph = parse_graph_metadata(graph_path)
    capture = make_capture(
        tmp_path,
        [make_node("main/1.0", "main-package", "host", consumer=True)],
    )

    validate_capture_graph(graph, capture)


def test_duplicate_tool_requires_nodes_with_identical_identity_are_deduplicated(
    tmp_path: Path,
) -> None:
    graph_path = tmp_path / "graph.json"
    graph_path.write_text(
        json.dumps(
            {
                "graph": {
                    "nodes": {
                        "0": {
                            "id": "0",
                            "recipe": "Consumer",
                            "ref": "main/1.0",
                            "package_id": "main-package",
                            "context": "host",
                            "dependencies": {"1": {"ref": "liba/1.0"}, "4": {"ref": "libb/1.0"}},
                        },
                        "1": {
                            "id": "1",
                            "recipe": "Cache",
                            "ref": "liba/1.0#reva",
                            "package_id": "liba-package",
                            "context": "host",
                            "binary": "Build",
                            "dependencies": {"2": {"ref": "common/1.0"}, "3": {"ref": "tool/1.0"}},
                        },
                        "2": {
                            "id": "2",
                            "recipe": "Cache",
                            "ref": "common/1.0#revc",
                            "package_id": "common-package",
                            "context": "host",
                            "binary": "Build",
                            "dependencies": {},
                        },
                        "3": {
                            "id": "3",
                            "recipe": "Cache",
                            "ref": "tool/1.0#revt",
                            "package_id": "tool-package",
                            "context": "build",
                            "binary": "Build",
                            "dependencies": {},
                        },
                        "4": {
                            "id": "4",
                            "recipe": "Cache",
                            "ref": "libb/1.0#revb",
                            "package_id": "libb-package",
                            "context": "host",
                            "binary": "Build",
                            "dependencies": {"2": {"ref": "common/1.0"}, "5": {"ref": "tool/1.0"}},
                        },
                        "5": {
                            "id": "5",
                            "recipe": "Cache",
                            "ref": "tool/1.0#revt",
                            "package_id": "tool-package",
                            "context": "build",
                            "binary": "Build",
                            "dependencies": {},
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    graph = parse_graph_metadata(graph_path)
    capture = make_capture(
        tmp_path,
        [
            make_node("main/1.0", "main-package", "host", consumer=True),
            make_node("liba/1.0#reva", "liba-package", "host"),
            make_node("libb/1.0#revb", "libb-package", "host"),
            make_node("common/1.0#revc", "common-package", "host"),
            make_node("tool/1.0#revt", "tool-package", "build"),
        ],
    )

    validate_capture_graph(graph, capture)

    tool_key = NodeKey("tool/1.0#revt", "tool-package", "build")
    assert graph.nodes_by_key[tool_key].node_id == "3"
    assert len(graph.nodes_by_id) == 5
    assert "5" not in graph.nodes_by_id
    assert set(graph.nodes_by_id["1"].dependency_ids) == {"2", "3"}
    assert set(graph.nodes_by_id["4"].dependency_ids) == {"2", "3"}


def test_tool_requires_with_different_recipe_revisions_are_not_merged(
    tmp_path: Path,
) -> None:
    graph_path = tmp_path / "graph.json"
    graph_path.write_text(
        json.dumps(
            {
                "graph": {
                    "nodes": {
                        "0": {
                            "id": "0",
                            "recipe": "Consumer",
                            "ref": "main/1.0",
                            "package_id": "main-package",
                            "context": "host",
                            "dependencies": {"1": {"ref": "liba/1.0"}, "2": {"ref": "libb/1.0"}},
                        },
                        "1": {
                            "id": "1",
                            "recipe": "Cache",
                            "ref": "liba/1.0#reva",
                            "package_id": "liba-package",
                            "context": "host",
                            "binary": "Build",
                            "dependencies": {"3": {"ref": "tool/1.0"}},
                        },
                        "2": {
                            "id": "2",
                            "recipe": "Cache",
                            "ref": "libb/1.0#revb",
                            "package_id": "libb-package",
                            "context": "host",
                            "binary": "Build",
                            "dependencies": {"4": {"ref": "tool/1.0"}},
                        },
                        "3": {
                            "id": "3",
                            "recipe": "Cache",
                            "ref": "tool/1.0#rev1",
                            "package_id": "tool-package",
                            "context": "build",
                            "binary": "Build",
                            "dependencies": {},
                        },
                        "4": {
                            "id": "4",
                            "recipe": "Cache",
                            "ref": "tool/1.0#rev2",
                            "package_id": "tool-package",
                            "context": "build",
                            "binary": "Build",
                            "dependencies": {},
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    graph = parse_graph_metadata(graph_path)

    assert NodeKey("tool/1.0#rev1", "tool-package", "build") in graph.nodes_by_key
    assert NodeKey("tool/1.0#rev2", "tool-package", "build") in graph.nodes_by_key
    assert len(graph.nodes_by_id) == 5


def test_duplicate_context_binary_is_allowed(tmp_path: Path) -> None:
    graph_path = tmp_path / "graph.json"
    graph_path.write_text(
        json.dumps(
            {
                "graph": {
                    "nodes": {
                        "0": {
                            "id": "0",
                            "recipe": "Consumer",
                            "ref": "main/1.0",
                            "package_id": "main-package",
                            "context": "host",
                            "dependencies": {"1": {"ref": "lib/1.0"}, "2": {"ref": "lib/1.0"}},
                        },
                        "1": {
                            "id": "1",
                            "recipe": "Cache",
                            "ref": "lib/1.0#rev",
                            "package_id": "lib-package",
                            "context": "host",
                            "binary": "Skip",
                            "dependencies": {},
                        },
                        "2": {
                            "id": "2",
                            "recipe": "Cache",
                            "ref": "lib/1.0#rev",
                            "package_id": "lib-package",
                            "context": "build",
                            "binary": "Build",
                            "dependencies": {},
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    graph = parse_graph_metadata(graph_path)
    capture = make_capture(
        tmp_path,
        [
            make_node("main/1.0", "main-package", "host", consumer=True),
            make_node("lib/1.0#rev", "lib-package", "build"),
        ],
    )

    validate_capture_graph(graph, capture)
