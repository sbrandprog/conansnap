import locale
import shutil
from dataclasses import replace
from pathlib import Path, PurePosixPath

from conansnap.config.loader import LoadedConfig
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.model.capture import RawCapture
from conansnap.model.graph import NodeContext
from conansnap.model.replay import (
    ArtifactPlan,
    ExternalRootMapping,
    ReplayCommand,
    ReplayNode,
    ReplayPhase,
    ReplayPlan,
    SnapshotRootMapping,
)
from conansnap.model.trace import CommandOperation
from conansnap.platforms.base import PlatformAdapter
from conansnap.preflight import user_conan_home
from conansnap.relocation.placeholders import snapshot_placeholder
from conansnap.relocation.roots import RootRegistry
from conansnap.relocation.text import relocate_plain_text, relocate_shell_text
from conansnap.replay.artifacts import command_kind, validate_cpack_results
from conansnap.replay.environment import replay_environment
from conansnap.replay.install import (
    INSTALL_ROOT_ID,
    append_install_prefix,
    cmake_build_root,
    relocate_install_prefix,
)


def _merge_nodes(capture: RawCapture) -> dict[str, NodeContext]:
    merged: dict[str, NodeContext] = {}
    for event in capture.phase_events:
        node = event.node
        previous = merged.get(node.stable_id)
        if previous is None:
            merged[node.stable_id] = node
            continue
        merged[node.stable_id] = replace(
            previous,
            recipe_folder=node.recipe_folder or previous.recipe_folder,
            source_folder=node.source_folder or previous.source_folder,
            build_folder=node.build_folder or previous.build_folder,
            generators_folder=node.generators_folder or previous.generators_folder,
            package_folder=node.package_folder or previous.package_folder,
        )
    return merged


def _register_roots(
    loaded: LoadedConfig,
    layout: ExportLayout,
    platform: PlatformAdapter,
    nodes: dict[str, NodeContext],
) -> tuple[
    RootRegistry,
    tuple[SnapshotRootMapping, ...],
    tuple[ExternalRootMapping, ...],
    dict[str, dict[str, str]],
]:
    registry = RootRegistry()
    snapshot_mappings: list[SnapshotRootMapping] = []
    external_mappings: list[ExternalRootMapping] = []
    node_root_ids: dict[str, dict[str, str]] = {}

    def add_snapshot(identifier: str, original: Path, snapshot_path: str) -> None:
        relative = PurePosixPath(snapshot_path)
        registry.add_snapshot(identifier, original, relative)
        snapshot_mappings.append(SnapshotRootMapping(identifier, original, relative))

    for node_id, node in nodes.items():
        roles = (
            ("source", node.source_folder),
            ("build", node.build_folder),
            ("generators", node.generators_folder),
            ("package", node.package_folder),
        )
        groups: dict[Path, list[str]] = {}
        for role, original in roles:
            if original is not None:
                original_root = platform.canonical_path(Path(original))
                groups.setdefault(original_root, []).append(role)

        node_root_ids[node_id] = {}
        shared_index = 0
        for original_root, group_roles in groups.items():
            if len(group_roles) == 1:
                role = group_roles[0]
                identifier = f"{node_id}-{role}"
                snapshot_path = f"work/{node_id}/{role}"
            else:
                identifier = f"{node_id}-shared-{shared_index}"
                snapshot_path = f"work/{node_id}/shared-{shared_index}"
                shared_index += 1
            add_snapshot(identifier, original_root, snapshot_path)
            for role in group_roles:
                node_root_ids[node_id][role] = identifier

    add_snapshot(INSTALL_ROOT_ID, layout.output / "out" / "install", "out/install")
    add_snapshot("out-artifact", layout.output / "out" / "artifact", "out/artifact")

    configured_external_roots = list(loaded.config.prerequisites.system_roots)
    for dependency in loaded.config.prerequisites.dependencies:
        configured_external_roots.extend(dependency.roots)
    seen_external: set[Path] = set()
    for configured_root in configured_external_roots:
        original_root = platform.canonical_path(Path(configured_root))
        if original_root in seen_external:
            continue
        seen_external.add(original_root)
        identifier = f"external-{len(external_mappings)}"
        registry.add_external(identifier, original_root)
        external_mappings.append(ExternalRootMapping(identifier, original_root))

    registry.add_forbidden("forbidden-conan-home", platform.canonical_path(layout.conan_home))
    registry.add_forbidden("forbidden-user-home", platform.canonical_path(user_conan_home()))
    registry.add_forbidden("forbidden-staging", platform.canonical_path(layout.staging))
    return registry, tuple(snapshot_mappings), tuple(external_mappings), node_root_ids


def _relocate_generated(
    capture: RawCapture,
    registry: RootRegistry,
    derived_root: Path,
) -> dict[str, Path]:
    relocated: dict[str, Path] = {}
    encoding = locale.getpreferredencoding(False)
    for node_id, source_root in capture.generated.items():
        destination = derived_root / "generated" / node_id
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copytree(source_root, destination)
        except OSError as exc:
            raise ExportError(f"Failed to copy generated templates for {node_id}: {exc}") from exc
        for path in sorted(destination.rglob("*")):
            if not path.is_file():
                continue
            data = path.read_bytes()
            try:
                text = data.decode(encoding)
            except UnicodeDecodeError:
                continue
            if path.suffix == ".sh":
                transformed = relocate_shell_text(text, registry)
            else:
                transformed = relocate_plain_text(text, registry)
            if transformed != text:
                path.write_bytes(transformed.encode(encoding))
        relocated[node_id] = destination
    return relocated


def _install_build_roots(
    capture: RawCapture,
    registry: RootRegistry,
    kinds: dict[str, str],
) -> set[str]:
    roots: set[str] = set()
    for operation in capture.operations:
        if not operation.node.consumer or kinds[operation.operation_id] != "install":
            continue
        build_root = cmake_build_root(operation, "install")
        located = registry.relocate_with_root(build_root)
        if located is None:
            raise ExportError(
                f"CMake install operation uses an unregistered build root {build_root}: "
                f"{operation.command}"
            )
        roots.add(located.root.identifier)
    return roots


def _relocate_command(
    operation: CommandOperation,
    kind: str,
    registry: RootRegistry,
    platform: PlatformAdapter,
    install_roots: set[str],
) -> ReplayCommand:
    command = relocate_shell_text(operation.command, registry)
    if operation.node.consumer and kind == "configure":
        build_root = cmake_build_root(operation, kind)
        located = registry.relocate_with_root(build_root)
        if located is not None and located.root.identifier in install_roots:
            command = append_install_prefix(command)
    if operation.node.consumer and kind == "install":
        command = relocate_install_prefix(command)
    return ReplayCommand(
        original_operation_id=operation.operation_id,
        command=command,
        cwd=registry.relocate_path(Path(operation.cwd)),
        environment=replay_environment(operation.environment, registry, platform),
        shell=operation.shell,
        scope=operation.scope,
        ignore_errors=operation.ignore_errors,
        quiet=operation.quiet,
        return_code=operation.return_code,
        cpack=kind == "cpack",
        install=kind == "install",
    )


def _artifact_plan(
    loaded: LoadedConfig,
    node_root_ids: dict[str, dict[str, str]],
) -> ArtifactPlan:
    main_roots = node_root_ids.get("main", {})
    build_root = main_roots.get("build")
    build_roots = (snapshot_placeholder(build_root),) if build_root is not None else ()
    return ArtifactPlan(globs=tuple(loaded.config.artifacts.globs), build_roots=build_roots)


def build_replay_plan(
    loaded: LoadedConfig,
    capture: RawCapture,
    layout: ExportLayout,
    platform: PlatformAdapter,
) -> ReplayPlan:
    validate_cpack_results(capture)
    merged_nodes = _merge_nodes(capture)
    replay_node_ids = {
        event.node.stable_id
        for event in capture.phase_events
        if event.phase in {"build", "package"}
    }
    nodes = {node_id: node for node_id, node in merged_nodes.items() if node_id in replay_node_ids}
    for operation in capture.operations:
        if operation.node.stable_id not in nodes:
            raise ExportError(
                f"Operation {operation.operation_id} has no corresponding replay phase "
                f"for node {operation.node.stable_id}"
            )
    registry, snapshot_mappings, external_mappings, node_root_ids = _register_roots(
        loaded, layout, platform, nodes
    )
    derived_root = layout.staging / "replay"
    try:
        derived_root.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        raise ExportError(f"Failed to create replay staging {derived_root}: {exc}") from exc
    generated = _relocate_generated(capture, registry, derived_root)

    kinds = {operation.operation_id: command_kind(operation) for operation in capture.operations}
    install_roots = _install_build_roots(capture, registry, kinds)
    operations = {
        operation.operation_id: _relocate_command(
            operation,
            kinds[operation.operation_id],
            registry,
            platform,
            install_roots,
        )
        for operation in capture.operations
    }

    replay_nodes: dict[str, ReplayNode] = {}
    replay_phases: list[ReplayPhase] = []
    seen_phases: set[tuple[str, str]] = set()
    for event in capture.phase_events:
        if event.phase not in {"build", "package"}:
            continue
        node_id = event.node.stable_id
        phase_key = (node_id, event.phase)
        if phase_key in seen_phases:
            raise ExportError(f"Duplicate replay phase {event.phase} for node {node_id}")
        seen_phases.add(phase_key)
        if node_id not in capture.sources:
            raise ExportError(f"Frozen source is missing for replay node {node_id}")
        if node_id not in replay_nodes:
            replay_nodes[node_id] = ReplayNode(
                node=nodes[node_id],
                frozen_source=capture.sources[node_id],
                generated_source=generated.get(node_id),
                root_ids=node_root_ids[node_id],
            )
        phase_operations = tuple(
            operations[operation.operation_id]
            for operation in capture.operations
            if operation.node.stable_id == node_id and operation.phase == event.phase
        )
        replay_phases.append(ReplayPhase(node_id, event.phase, phase_operations))

    return ReplayPlan(
        derived_root=derived_root,
        snapshot_roots=snapshot_mappings,
        external_roots=external_mappings,
        nodes=replay_nodes,
        phases=tuple(replay_phases),
        artifacts=_artifact_plan(loaded, node_root_ids),
    )
