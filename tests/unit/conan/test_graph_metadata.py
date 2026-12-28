import json
from pathlib import Path

import pytest

from conansnap.conan.metadata import (
    parse_build_order_metadata,
    parse_graph_metadata,
    validate_capture_graph,
)
from conansnap.errors import ExportError
from conansnap.model.capture import PhaseEvent, RawCapture
from conansnap.model.graph import NodeContext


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
                            "dependencies": {"2": {"ref": "libb/1.0"}},
                        },
                        "2": {
                            "id": "2",
                            "recipe": "Cache",
                            "ref": "libb/1.0#revb",
                            "package_id": "libb-package",
                            "context": "build",
                            "dependencies": {},
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )


def write_build_order(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "order": [
                    [
                        {
                            "ref": "libb/1.0#revb",
                            "packages": [
                                [
                                    {
                                        "package_id": "libb-package",
                                        "context": "build",
                                        "binary": "Build",
                                    }
                                ]
                            ],
                        },
                        {
                            "ref": "liba/1.0#rev",
                            "packages": [
                                [
                                    {
                                        "package_id": "lib-package",
                                        "context": "host",
                                        "binary": "Build",
                                    }
                                ]
                            ],
                        },
                    ]
                ]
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
        build_order_path=tmp_path / "build-order.json",
        lockfile_path=tmp_path / "conan.lock",
    )


def test_graph_and_build_order_metadata_are_parsed_and_validated(tmp_path: Path) -> None:
    graph_path = tmp_path / "graph.json"
    order_path = tmp_path / "build-order.json"
    write_graph(graph_path)
    write_build_order(order_path)

    graph = parse_graph_metadata(graph_path)
    build_order = parse_build_order_metadata(order_path)
    capture = make_capture(
        tmp_path,
        [
            make_node("main/1.0", "main-package", "host", consumer=True),
            make_node("liba/1.0#rev", "lib-package", "host"),
            make_node("libb/1.0#revb", "libb-package", "build"),
        ],
    )

    validate_capture_graph(graph, build_order, capture)

    assert graph.consumer is not None
    assert graph.consumer.node_id == "0"
    assert len(graph.nodes_by_key) == 2
    assert len(build_order.packages) == 2


def test_build_order_requires_captured_node(tmp_path: Path) -> None:
    graph_path = tmp_path / "graph.json"
    order_path = tmp_path / "build-order.json"
    write_graph(graph_path)
    write_build_order(order_path)

    graph = parse_graph_metadata(graph_path)
    build_order = parse_build_order_metadata(order_path)
    capture = make_capture(
        tmp_path,
        [
            make_node("main/1.0", "main-package", "host", consumer=True),
            make_node("liba/1.0#rev", "lib-package", "host"),
        ],
    )

    with pytest.raises(ExportError, match="build-order requires a node that was not captured"):
        validate_capture_graph(graph, build_order, capture)


def test_unknown_captured_node_is_rejected(tmp_path: Path) -> None:
    graph_path = tmp_path / "graph.json"
    order_path = tmp_path / "build-order.json"
    write_graph(graph_path)
    write_build_order(order_path)
    graph = parse_graph_metadata(graph_path)
    build_order = parse_build_order_metadata(order_path)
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
        validate_capture_graph(graph, build_order, capture)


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
                            "dependencies": {},
                        },
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    order_path = tmp_path / "build-order.json"
    order_path.write_text(json.dumps({"order": []}), encoding="utf-8")
    graph = parse_graph_metadata(graph_path)
    build_order = parse_build_order_metadata(order_path)
    capture = make_capture(
        tmp_path,
        [
            make_node("edmain/1.0", "main-package", "host", consumer=True),
            make_node("editable/1.0#rev", "editable-package", "host"),
        ],
    )

    validate_capture_graph(graph, build_order, capture)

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
                            "dependencies": {},
                        },
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    order_path = tmp_path / "build-order.json"
    order_path.write_text(json.dumps({"order": []}), encoding="utf-8")
    graph = parse_graph_metadata(graph_path)
    build_order = parse_build_order_metadata(order_path)
    capture = make_capture(
        tmp_path,
        [make_node("main/1.0", "main-package", "host", consumer=True)],
    )

    validate_capture_graph(graph, build_order, capture)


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
                            "dependencies": {},
                        },
                        "2": {
                            "id": "2",
                            "recipe": "Cache",
                            "ref": "lib/1.0#rev",
                            "package_id": "lib-package",
                            "context": "build",
                            "dependencies": {},
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    order_path = tmp_path / "build-order.json"
    order_path.write_text(
        json.dumps(
            {
                "order": [
                    [
                        {
                            "ref": "lib/1.0#rev",
                            "packages": [
                                [
                                    {
                                        "package_id": "lib-package",
                                        "context": "build",
                                        "binary": "Build",
                                    }
                                ]
                            ],
                        }
                    ]
                ]
            }
        ),
        encoding="utf-8",
    )
    graph = parse_graph_metadata(graph_path)
    build_order = parse_build_order_metadata(order_path)
    capture = make_capture(
        tmp_path,
        [
            make_node("main/1.0", "main-package", "host", consumer=True),
            make_node("lib/1.0#rev", "lib-package", "build"),
        ],
    )

    validate_capture_graph(graph, build_order, capture)
