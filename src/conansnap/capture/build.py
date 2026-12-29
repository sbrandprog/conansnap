from pathlib import Path

from conansnap.capture.generated import write_generated_capture_rules
from conansnap.conan.home import ConanHomeSession
from conansnap.conan.metadata import (
    ConanInvocation,
    MetadataPaths,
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
    main_project_root = Path(loaded.config.project.root)
    log_event(
        "METADATA",
        f"Capture metadata paths: graph={metadata_paths.graph} "
        f"lockfile={metadata_paths.lockfile}",
    )

    home.install_tracing_hook()
    arguments = [
        "build",
        *invocation.arguments(),
        "--format=json",
        "--out-file",
        str(metadata_paths.graph),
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
        main_project_root,
    )
    for path in (metadata_paths.graph, metadata_paths.lockfile):
        if not path.is_file():
            raise ExportError(f"Expected capture metadata was not created: {path}")
    log_event(
        "METADATA",
        f"Captured graph and lockfile from conan build: "
        f"graph={metadata_paths.graph} lockfile={metadata_paths.lockfile}",
    )
    capture = RawCapture.load(layout.staging)
    actual_order = [
        f"{event.node.reference} (context={event.node.context}, "
        f"package_id={event.node.package_id}):{event.phase}"
        for event in capture.phase_events
        if event.phase in {"build", "package"}
    ]
    log_event(
        "CAPTURE",
        f"Captured actual build order from conan build: {actual_order}",
    )
    log_event(
        "CAPTURE",
        f"Loaded raw capture: operations={len(capture.operations)} "
        f"events={len(capture.phase_events)} sources={len(capture.sources)} "
        f"generated={len(capture.generated)} "
        f"additional_generated={len(capture.additional_generated)}",
    )
    verify_main_source_root(metadata_paths.graph, main_project_root, platform)
    log_event(
        "CAPTURE",
        f"Verified main source root within project root {main_project_root}",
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
    validate_capture_graph(graph, capture)
    log_event(
        "CAPTURE",
        f"Validated capture graph: nodes={len(graph.nodes_by_id)}",
    )
    return capture
