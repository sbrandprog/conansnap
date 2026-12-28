from pathlib import Path

from conansnap.capture.generated import write_generated_capture_rules
from conansnap.conan.home import ConanHomeSession
from conansnap.conan.metadata import (
    ConanInvocation,
    MetadataPaths,
    capture_metadata,
    parse_build_order_metadata,
    parse_graph_metadata,
    validate_capture_graph,
    verify_main_source_root,
)
from conansnap.conan.wrapper import validate_runtime
from conansnap.config.loader import LoadedConfig
from conansnap.diagnostics.actions import log_event
from conansnap.diagnostics.debug import write_child_debug_context
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.model.capture import RawCapture
from conansnap.platforms.base import PlatformAdapter


def capture_project(
    loaded: LoadedConfig,
    layout: ExportLayout,
    platform: PlatformAdapter,
    home: ConanHomeSession,
) -> RawCapture:
    validate_runtime()
    try:
        layout.staging.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        raise ExportError(f"Failed to create staging directory {layout.staging}: {exc}") from exc
    log_event("STAGING", f"Created staging directory {layout.staging}")

    write_generated_capture_rules(
        layout.staging,
        list(loaded.config.generated_capture),
    )
    log_event(
        "GENERATED",
        f"Wrote {len(loaded.config.generated_capture)} generated capture rule(s) "
        f"to staging",
    )
    invocation = ConanInvocation.from_config(loaded.config)
    metadata_paths = MetadataPaths.from_layout(layout)
    log_event(
        "METADATA",
        f"Capture metadata paths: graph={metadata_paths.graph} "
        f"build_order={metadata_paths.build_order} "
        f"lockfile={metadata_paths.lockfile}",
    )
    capture_metadata(invocation, home.runner, home.path, metadata_paths)
    configured_source_root = Path(loaded.config.project.source_root or loaded.config.project.recipe)
    verify_main_source_root(metadata_paths.graph, configured_source_root, platform)
    log_event(
        "CAPTURE",
        f"Verified main source root {configured_source_root} against graph metadata",
    )

    home.install_tracing_hook()
    arguments = [
        "build",
        *invocation.arguments(),
        "--lockfile-out",
        str(metadata_paths.lockfile),
    ]
    log_event(
        "CAPTURE",
        f"Starting original Conan build with {len(arguments)} arguments",
    )
    write_child_debug_context(layout.staging)
    home.register_build_results(layout.staging)
    home.runner.run_capture(
        arguments,
        home.path,
        layout.staging,
        configured_source_root,
    )
    for path in (metadata_paths.graph, metadata_paths.build_order, metadata_paths.lockfile):
        if not path.is_file():
            raise ExportError(f"Expected capture metadata was not created: {path}")
        log_event("METADATA", f"Captured metadata file: {path}")
    capture = RawCapture.load(layout.staging)
    log_event(
        "CAPTURE",
        f"Loaded raw capture: operations={len(capture.operations)} "
        f"events={len(capture.phase_events)} sources={len(capture.sources)} "
        f"generated={len(capture.generated)} "
        f"additional_generated={len(capture.additional_generated)}",
    )
    graph = parse_graph_metadata(metadata_paths.graph)
    for graph_node in graph.nodes_by_id.values():
        log_event(
            "GRAPH",
            f"Graph node {graph_node.node_id}: recipe={graph_node.recipe} "
            f"reference={graph_node.key.reference} "
            f"package_id={graph_node.key.package_id} "
            f"context={graph_node.key.context} consumer={graph_node.consumer}",
        )
    build_order = parse_build_order_metadata(metadata_paths.build_order)
    validate_capture_graph(graph, build_order, capture)
    log_event(
        "CAPTURE",
        f"Validated capture graph: nodes={len(graph.nodes_by_id)} "
        f"build_order_packages={len(build_order.packages)}",
    )
    return capture
