import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from conansnap.conan.commands import ConanCommandRunner
from conansnap.config.models import ConansnapConfig
from conansnap.diagnostics.actions import log_event
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.model.capture import RawCapture
from conansnap.model.graph import NodeKey
from conansnap.platforms.base import PlatformAdapter


@dataclass(frozen=True)
class ConanInvocation:
    recipe: str
    host_profile: str
    build_profile: str
    host_options: dict[str, str]
    build_options: dict[str, str]
    lockfile: str

    @classmethod
    def from_config(cls, config: ConansnapConfig) -> "ConanInvocation":
        build_profile = config.conan.profiles.build or config.conan.profiles.host
        return cls(
            recipe=config.project.recipe,
            host_profile=config.conan.profiles.host,
            build_profile=build_profile,
            host_options=dict(config.conan.options.host),
            build_options=dict(config.conan.options.build),
            lockfile=config.conan.lockfile,
        )

    def arguments(self) -> list[str]:
        arguments = [
            self.recipe,
            "--profile:host",
            self.host_profile,
            "--profile:build",
            self.build_profile,
            "--lockfile",
            self.lockfile,
            "--build=*",
        ]
        for name, value in self.host_options.items():
            arguments.extend(["-o", f"{name}={value}"])
        for name, value in self.build_options.items():
            arguments.extend(["-o:b", f"{name}={value}"])
        return arguments


@dataclass(frozen=True)
class MetadataPaths:
    graph: Path
    build_order: Path
    lockfile: Path

    @classmethod
    def from_layout(cls, layout: ExportLayout) -> "MetadataPaths":
        root = layout.staging / "metadata"
        return cls(
            graph=root / "graph.json",
            build_order=root / "build-order.json",
            lockfile=root / "conan.lock",
        )


def capture_metadata(
    invocation: ConanInvocation,
    runner: ConanCommandRunner,
    home: Path,
    paths: MetadataPaths,
) -> None:
    paths.graph.parent.mkdir(parents=True, exist_ok=True)
    common = invocation.arguments()
    log_event(
        "METADATA",
        f"Collecting Conan graph metadata into {paths.graph}",
    )
    runner.run(
        [
            "graph",
            "info",
            *common,
            "--format=json",
            "--out-file",
            str(paths.graph),
        ],
        home,
    )
    log_event(
        "METADATA",
        f"Collecting Conan build-order metadata into {paths.build_order}",
    )
    runner.run(
        [
            "graph",
            "build-order",
            *common,
            "--format=json",
            "--out-file",
            str(paths.build_order),
        ],
        home,
    )


def _consumer_node(graph_path: Path) -> dict[str, Any]:
    try:
        document = json.loads(graph_path.read_text(encoding="utf-8"))
        nodes = document["graph"]["nodes"]
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ExportError(f"Failed to read Conan graph metadata {graph_path}: {exc}") from exc
    for node in nodes.values():
        if node.get("recipe") in {"Consumer", "Editable"}:
            return cast(dict[str, Any], node)
    raise ExportError(f"Conan graph does not contain a main consumer node: {graph_path}")


def verify_main_source_root(
    graph_path: Path,
    configured_source_root: Path,
    platform: PlatformAdapter,
) -> None:
    node = _consumer_node(graph_path)
    source_folder = node.get("source_folder")
    if source_folder is None:
        return
    expected = platform.canonical_path(configured_source_root)
    actual = platform.canonical_path(Path(source_folder))
    if actual != expected:
        raise ExportError(
            f"Main project source root mismatch: configured {expected}, actual {actual}"
        )


@dataclass(frozen=True)
class GraphNode:
    node_id: str
    key: NodeKey
    recipe: str
    dependency_ids: tuple[str, ...]
    skipped_dependency_ids: frozenset[str]
    source_folder: str | None
    build_folder: str | None
    generators_folder: str | None
    package_folder: str | None
    consumer: bool


@dataclass(frozen=True)
class GraphMetadata:
    nodes_by_id: dict[str, GraphNode]
    nodes_by_key: dict[NodeKey, GraphNode]
    consumer: GraphNode | None

    def dependency_ids(self, node: GraphNode) -> tuple[str, ...]:
        return tuple(
            node_id for node_id in node.dependency_ids if node_id in self.nodes_by_id
        )


@dataclass(frozen=True)
class BuildOrderPackage:
    key: NodeKey
    binary: str

    @property
    def requires_steps(self) -> bool:
        return self.binary.lower() in {"build", "editablebuild", "missing"}


@dataclass(frozen=True)
class BuildOrderMetadata:
    packages: tuple[BuildOrderPackage, ...]


def _read_json(path: Path, description: str) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ExportError(f"Failed to read {description} {path}: {exc}") from exc
    if not isinstance(document, dict):
        raise ExportError(f"Invalid {description} {path}: expected a JSON object")
    return document


def _optional_folder(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ExportError(f"Invalid folder value in Conan metadata: {value!r}")
    return value


def parse_graph_metadata(graph_path: Path) -> GraphMetadata:
    document = _read_json(graph_path, "Conan graph metadata")
    graph = document.get("graph")
    if not isinstance(graph, dict):
        raise ExportError(f"Invalid Conan graph metadata {graph_path}: missing graph")
    raw_nodes = graph.get("nodes")
    if not isinstance(raw_nodes, dict):
        raise ExportError(f"Invalid Conan graph metadata {graph_path}: missing nodes")
    root = graph.get("root")
    root_ids: set[str] = set()
    if isinstance(root, dict):
        if "id" in root:
            root_ids.add(str(root["id"]))
        root_ids.update(str(key) for key in root)
        root_ids.discard("id")
    elif isinstance(root, str):
        root_ids.add(root)
    nodes_by_id: dict[str, GraphNode] = {}
    nodes_by_key: dict[NodeKey, GraphNode] = {}
    consumer: GraphNode | None = None
    for raw_id, raw_node in raw_nodes.items():
        if not isinstance(raw_node, dict):
            raise ExportError(f"Invalid Conan graph node {raw_id} in {graph_path}")
        node_id = str(raw_node.get("id", raw_id))
        recipe = str(raw_node.get("recipe", ""))
        reference = raw_node.get("ref")
        if not isinstance(reference, str):
            reference = ""
        raw_package_id = raw_node.get("package_id")
        package_id = str(raw_package_id) if raw_package_id is not None else None
        context_value = raw_node.get("context")
        context = str(context_value) if context_value is not None else ""
        dependencies_value = raw_node.get("dependencies")
        skipped_dependency_ids: set[str] = set()
        if isinstance(dependencies_value, dict):
            dependency_ids = tuple(str(key) for key in dependencies_value)
            for key, edge in dependencies_value.items():
                if isinstance(edge, dict) and edge.get("skip"):
                    skipped_dependency_ids.add(str(key))
        else:
            dependency_ids = ()
        is_consumer = node_id in root_ids or recipe == "Consumer" or (
            not root_ids and recipe == "Editable"
        )
        node = GraphNode(
            node_id=node_id,
            key=NodeKey(reference, package_id, context),
            recipe=recipe,
            dependency_ids=dependency_ids,
            skipped_dependency_ids=frozenset(skipped_dependency_ids),
            source_folder=_optional_folder(raw_node.get("source_folder")),
            build_folder=_optional_folder(raw_node.get("build_folder")),
            generators_folder=_optional_folder(raw_node.get("generators_folder")),
            package_folder=_optional_folder(raw_node.get("package_folder")),
            consumer=is_consumer,
        )
        nodes_by_id[node_id] = node
        if not is_consumer:
            previous = nodes_by_key.get(node.key)
            if previous is not None and previous.node_id != node.node_id:
                raise ExportError(
                    f"Duplicate Conan graph node identity in {graph_path}: "
                    f"{node.key.reference} ({node.key.context}, package {node.key.package_id})"
                )
            nodes_by_key[node.key] = node
        elif consumer is None:
            consumer = node
    if consumer is None:
        raise ExportError(f"Conan graph does not contain a main consumer node: {graph_path}")
    return GraphMetadata(
        nodes_by_id=nodes_by_id,
        nodes_by_key=nodes_by_key,
        consumer=consumer,
    )


def _iter_build_order_packages(value: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                result.append(item)
            elif isinstance(item, list):
                result.extend(_iter_build_order_packages(item))
    return result


def parse_build_order_metadata(build_order_path: Path) -> BuildOrderMetadata:
    document = _read_json(build_order_path, "Conan build-order metadata")
    order = document.get("order", [])
    if not isinstance(order, list):
        raise ExportError(f"Invalid Conan build-order metadata {build_order_path}")
    packages: list[BuildOrderPackage] = []
    for group in order:
        if not isinstance(group, list):
            raise ExportError(f"Invalid Conan build-order group in {build_order_path}")
        for entry in group:
            if not isinstance(entry, dict):
                raise ExportError(f"Invalid Conan build-order entry in {build_order_path}")
            reference = entry.get("ref")
            if not isinstance(reference, str) or not reference:
                raise ExportError(
                    f"Invalid Conan build-order entry reference in {build_order_path}"
                )
            for package in _iter_build_order_packages(entry.get("packages", [])):
                raw_package_id = package.get("package_id")
                package_id = str(raw_package_id) if raw_package_id is not None else None
                context_value = package.get("context")
                context = str(context_value) if context_value is not None else ""
                binary_value = package.get("binary")
                if not isinstance(binary_value, str):
                    raise ExportError(
                        f"Invalid Conan build-order binary field in {build_order_path}"
                    )
                packages.append(
                    BuildOrderPackage(
                        key=NodeKey(reference, package_id, context),
                        binary=binary_value,
                    )
                )
    return BuildOrderMetadata(packages=tuple(packages))


def _reachable_node_ids(graph: GraphMetadata) -> set[str]:
    if graph.consumer is None:
        return set()
    reachable: set[str] = set()
    queue = [
        node_id
        for node_id in graph.dependency_ids(graph.consumer)
        if node_id not in graph.consumer.skipped_dependency_ids
    ]
    while queue:
        node_id = queue.pop()
        if node_id in reachable:
            continue
        reachable.add(node_id)
        node = graph.nodes_by_id.get(node_id)
        if node is not None:
            queue.extend(
                child_id
                for child_id in graph.dependency_ids(node)
                if child_id not in node.skipped_dependency_ids
            )
    return reachable


def validate_capture_graph(
    graph: GraphMetadata,
    build_order: BuildOrderMetadata,
    capture: RawCapture,
) -> None:
    captured_nodes: dict[NodeKey, Any] = {}
    for event in capture.phase_events:
        node = event.node
        key = node.key
        captured_nodes[key] = node
        if node.consumer:
            if graph.consumer is None:
                raise ExportError("Captured main consumer is missing from Conan graph metadata")
            continue
        if key not in graph.nodes_by_key:
            raise ExportError(
                f"Captured node is not present in Conan graph metadata: "
                f"{node.reference} ({node.context}, package {node.package_id})"
            )

    for package in build_order.packages:
        if not package.requires_steps:
            continue
        if package.key not in captured_nodes:
            raise ExportError(
                f"Conan build-order requires a node that was not captured: "
                f"{package.key.reference} ({package.key.context}, "
                f"package {package.key.package_id})"
            )

    skipped_keys = {
        package.key for package in build_order.packages if not package.requires_steps
    }
    for node_id in _reachable_node_ids(graph):
        dependency_node = graph.nodes_by_id.get(node_id)
        if dependency_node is None or dependency_node.consumer:
            continue
        if dependency_node.recipe == "Platform":
            continue
        if dependency_node.key in captured_nodes or dependency_node.key in skipped_keys:
            continue
        if any(
            captured.reference == dependency_node.key.reference
            and captured.package_id == dependency_node.key.package_id
            for captured in captured_nodes
        ):
            continue
        raise ExportError(
            f"Required dependency node is missing from capture: "
            f"{dependency_node.key.reference} "
            f"({dependency_node.key.context}, package {dependency_node.key.package_id})"
        )
