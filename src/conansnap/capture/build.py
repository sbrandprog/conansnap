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

    write_generated_capture_rules(
        layout.staging,
        list(loaded.config.generated_capture),
    )
    invocation = ConanInvocation.from_config(loaded.config)
    metadata_paths = MetadataPaths.from_layout(layout)
    capture_metadata(invocation, home.runner, home.path, metadata_paths)
    configured_source_root = Path(loaded.config.project.source_root or loaded.config.project.recipe)
    verify_main_source_root(metadata_paths.graph, configured_source_root, platform)

    home.install_tracing_hook()
    arguments = [
        "build",
        *invocation.arguments(),
        "--lockfile-out",
        str(metadata_paths.lockfile),
    ]
    home.runner.run_capture(
        arguments,
        home.path,
        layout.staging,
        configured_source_root,
    )
    for path in (metadata_paths.graph, metadata_paths.build_order, metadata_paths.lockfile):
        if not path.is_file():
            raise ExportError(f"Expected capture metadata was not created: {path}")
    capture = RawCapture.load(layout.staging)
    graph = parse_graph_metadata(metadata_paths.graph)
    build_order = parse_build_order_metadata(metadata_paths.build_order)
    validate_capture_graph(graph, build_order, capture)
    return capture
