import locale
import os
import stat
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from conansnap.capture.staging import ensure_no_symlinks
from conansnap.config.loader import LoadedConfig
from conansnap.diagnostics.actions import is_action_log_enabled, log_event
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.model.capture import AdditionalGeneratedTemplate, RawCapture
from conansnap.model.file_ops import FileOperation
from conansnap.model.graph import NodeContext
from conansnap.model.replay import (
    ArtifactPlan,
    ExternalRootMapping,
    GeneratedTextFormat,
    ReplayCommand,
    ReplayFileOperation,
    ReplayGeneratedEntry,
    ReplayGeneratedFile,
    ReplayNode,
    ReplayPhase,
    ReplayPlan,
    ReplayPreparation,
    SnapshotRootMapping,
)
from conansnap.model.trace import CommandOperation
from conansnap.platforms.base import PlatformAdapter
from conansnap.preflight import user_conan_home
from conansnap.relocation.placeholders import RootKind, snapshot_placeholder
from conansnap.relocation.roots import RootRegistry
from conansnap.relocation.text import (
    relocate_cmake_text,
    relocate_json_text,
    relocate_plain_text,
    relocate_shell_text,
)
from conansnap.replay.artifacts import command_kind, validate_cpack_results
from conansnap.replay.environment import (
    prepare_config_environment,
    replay_environment,
)
from conansnap.replay.external_tools import (
    ExternalToolExclusions,
    build_external_tool_exclusions,
)
from conansnap.replay.file_operations import relocate_file_operation
from conansnap.replay.install import (
    INSTALL_ROOT_ID,
    append_install_prefix,
    cmake_build_root,
    relocate_install_prefix,
)


@dataclass(frozen=True)
class _CollectedGeneratedTemplate:
    root_id: str
    destination: PurePosixPath
    data: bytes
    mode: int
    origin: str
    additional: bool


@dataclass(frozen=True)
class _RelocatedGenerated:
    root: Path
    entries: tuple[ReplayGeneratedEntry, ...]
    text_files: tuple[ReplayGeneratedFile, ...]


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


def _snapshot_paths_for_node(
    node_id: str,
    groups: dict[Path, list[str]],
) -> dict[Path, str]:
    base_paths: dict[Path, str] = {}
    shared_index = 0
    for original, roles in groups.items():
        if len(roles) == 1:
            base_paths[original] = f"work/{node_id}/{roles[0]}"
        else:
            base_paths[original] = f"work/{node_id}/shared-{shared_index}"
            shared_index += 1
    assigned: dict[Path, str] = {}
    for original in sorted(groups, key=lambda path: len(path.parts)):
        parent_candidates = [
            parent for parent in groups if parent != original and parent in original.parents
        ]
        if parent_candidates:
            parent = max(parent_candidates, key=lambda path: len(path.parts))
            relative = original.relative_to(parent)
            assigned[original] = f"{assigned[parent]}/{relative.as_posix()}"
        else:
            assigned[original] = base_paths[original]
    return assigned


def _register_roots(
    loaded: LoadedConfig,
    layout: ExportLayout,
    platform: PlatformAdapter,
    nodes: dict[str, NodeContext],
    package_aliases: dict[str, tuple[Path, ...]],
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

    def add_snapshot(
        identifier: str,
        original: Path,
        snapshot_path: str,
        owner_node_id: str | None = None,
    ) -> None:
        relative = PurePosixPath(snapshot_path)
        registry.add_snapshot(
            identifier, original, relative, owner_node_id=owner_node_id
        )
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
        snapshot_paths = _snapshot_paths_for_node(node_id, groups)
        shared_index = 0
        for original_root, group_roles in groups.items():
            if len(group_roles) == 1:
                identifier = f"{node_id}-{group_roles[0]}"
            else:
                identifier = f"{node_id}-shared-{shared_index}"
                shared_index += 1
            add_snapshot(
                identifier,
                original_root,
                snapshot_paths[original_root],
                owner_node_id=node_id,
            )
            for role in group_roles:
                node_root_ids[node_id][role] = identifier

        package_identifier = node_root_ids[node_id].get("package")
        if package_identifier is not None:
            package_mapping = next(
                mapping
                for mapping in snapshot_mappings
                if mapping.identifier == package_identifier
            )
            for alias_index, alias_path in enumerate(package_aliases.get(node_id, ())):
                canonical_alias = platform.canonical_path(alias_path)
                if canonical_alias == package_mapping.original_root:
                    continue
                alias_identifier = f"{node_id}-package-alias-{alias_index}"
                registry.add_snapshot(
                    alias_identifier,
                    canonical_alias,
                    package_mapping.snapshot_path,
                    owner_node_id=node_id,
                )
                snapshot_mappings.append(
                    SnapshotRootMapping(
                        alias_identifier,
                        canonical_alias,
                        package_mapping.snapshot_path,
                    )
                )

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
    for mapping in snapshot_mappings:
        materialized = layout.verify_root / "snapshot" / mapping.snapshot_path
        log_event(
            "RELOCATION",
            f"{mapping.original_root} -> "
            f"@@SNAPSHOT_ROOT:{mapping.identifier}@@ -> {materialized}",
        )
    for external_mapping in external_mappings:
        log_event(
            "RELOCATION",
            f"{external_mapping.original_root} -> "
            f"@@SNAPSHOT_EXTERNAL_ROOT:{external_mapping.identifier}@@ -> "
            f"{external_mapping.original_root}",
        )
    return registry, tuple(snapshot_mappings), tuple(external_mappings), node_root_ids


_BINARY_COMPONENT_DELIMITERS = b"/ \t\r\n'\"`;|&<>()[]{},:\0"


def _binary_contains_path(data: bytes, path: bytes) -> bool:
    start = 0
    while True:
        index = data.find(path, start)
        if index < 0:
            return False
        end = index + len(path)
        if end == len(data) or data[end] in _BINARY_COMPONENT_DELIMITERS:
            return True
        start = index + 1


def _binary_contains_registered_root(data: bytes, encoding: str, registry: RootRegistry) -> bool:
    for root in registry.roots:
        if root.kind is RootKind.EXTERNAL:
            continue
        try:
            encoded_root = root.text_root.encode(encoding)
        except UnicodeEncodeError as exc:
            raise ExportError(
                f"Cannot represent registered path {root.text_root} using {encoding}"
            ) from exc
        if encoded_root and _binary_contains_path(data, encoded_root):
            return True
    return False


def _generated_format(path: Path, text: str) -> GeneratedTextFormat:
    suffix = path.suffix
    if suffix == ".cmake":
        return "cmake"
    if suffix == ".json":
        return "json"
    if suffix in {".sh", ".bash", ".env", ".rsp"}:
        return "shell"
    if text.startswith("#!"):
        first_line = text.split("\n", 1)[0]
        for token in first_line[2:].split():
            if token.rsplit("/", 1)[-1] in {"sh", "bash", "dash", "ksh", "zsh"}:
                return "shell"
    return "plain"


def _relocate_generated_text(
    text: str,
    text_format: GeneratedTextFormat,
    registry: RootRegistry,
    node_id: str,
) -> str:
    if text_format == "shell":
        return relocate_shell_text(text, registry, node_id)
    if text_format == "cmake":
        return relocate_cmake_text(text, registry, node_id)
    if text_format == "json":
        return relocate_json_text(text, registry, node_id)
    return relocate_plain_text(text, registry, node_id)


def _validate_additional_generated(
    loaded: LoadedConfig,
    capture: RawCapture,
    replay_node_ids: set[str],
) -> dict[str, tuple[AdditionalGeneratedTemplate, ...]]:
    active = [
        template
        for template in capture.additional_generated
        if template.node_id in replay_node_ids
    ]
    for index, rule in enumerate(loaded.config.generated_capture):
        if not rule.required:
            continue
        if not any(template.rule_index == index for template in active):
            log_event(
                "GENERATED",
                f"Required generated capture rule did not match any active "
                f"build root: {rule.glob!r}",
            )
            raise ExportError(
                f"Required generated capture rule did not match any build root: {rule.glob}"
            )
    grouped: dict[str, list[AdditionalGeneratedTemplate]] = {}
    for template in active:
        grouped.setdefault(template.node_id, []).append(template)
    return {node_id: tuple(templates) for node_id, templates in grouped.items()}


def _validate_relative_generated_path(path: PurePosixPath, description: str) -> None:
    if path.is_absolute() or not path.parts or any(
        part in {"", ".", ".."} for part in path.parts
    ):
        raise ExportError(f"Unsafe {description}: {path}")


def _additional_root_id(
    template: AdditionalGeneratedTemplate,
    root_ids: dict[str, str],
    node_id: str,
) -> str:
    role = template.source_role or "build"
    root_id = root_ids.get(role)
    if root_id is None:
        raise ExportError(
            f"Build root '{role}' is missing for additional generated template "
            f"of node {node_id}: {template.source_root}"
        )
    return root_id


def _storage_paths_conflict(
    candidate: PurePosixPath,
    used: tuple[PurePosixPath, ...],
) -> bool:
    for existing in used:
        if candidate == existing:
            return True
        if candidate in existing.parents or existing in candidate.parents:
            return True
    return False


def _relocate_generated(
    capture: RawCapture,
    registry: RootRegistry,
    derived_root: Path,
    replay_node_ids: set[str],
    exclusions: ExternalToolExclusions,
    additional_generated: dict[str, tuple[AdditionalGeneratedTemplate, ...]],
    node_root_ids: dict[str, dict[str, str]],
) -> dict[str, _RelocatedGenerated]:
    relocated: dict[str, _RelocatedGenerated] = {}
    encoding = locale.getpreferredencoding(False)
    node_ids = [
        node_id for node_id in capture.generated if node_id in replay_node_ids
    ]
    node_ids.extend(
        sorted(node_id for node_id in additional_generated if node_id not in node_ids)
    )
    for node_id in node_ids:
        root_ids = node_root_ids[node_id]
        collected: list[_CollectedGeneratedTemplate] = []
        source_root = capture.generated.get(node_id)
        if source_root is not None:
            ensure_no_symlinks(source_root, f"Generated tree for node {node_id}")
            if not source_root.is_dir():
                raise ExportError(
                    f"Generated source is not a directory for node {node_id}: {source_root}"
                )
            generators_root_id = root_ids.get("generators")
            if generators_root_id is None:
                raise ExportError(f"Generators root is missing for replay node {node_id}")
            for path in sorted(source_root.rglob("*")):
                if not path.is_file():
                    continue
                relative = PurePosixPath(path.relative_to(source_root).as_posix())
                _validate_relative_generated_path(
                    relative, f"generated template path for node {node_id}"
                )
                try:
                    data = path.read_bytes()
                    mode = stat.S_IMODE(path.stat().st_mode)
                except OSError as exc:
                    raise ExportError(
                        f"Failed to read generated template {path}: {exc}"
                    ) from exc
                collected.append(
                    _CollectedGeneratedTemplate(
                        root_id=generators_root_id,
                        destination=relative,
                        data=data,
                        mode=mode,
                        origin=str(path),
                        additional=False,
                    )
                )
        for additional in additional_generated.get(node_id, ()):
            additional_destination = additional.destination
            _validate_relative_generated_path(
                additional_destination,
                f"additional generated template destination for node {node_id}",
            )
            root_id = _additional_root_id(additional, root_ids, node_id)
            staging_path = additional.staging_path
            if staging_path.is_symlink() or not staging_path.is_file():
                raise ExportError(
                    f"Additional generated template is not a regular file: {staging_path}"
                )
            try:
                data = staging_path.read_bytes()
                mode = stat.S_IMODE(staging_path.stat().st_mode)
            except OSError as exc:
                raise ExportError(
                    f"Failed to read additional generated template {staging_path}: {exc}"
                ) from exc
            collected.append(
                _CollectedGeneratedTemplate(
                    root_id=root_id,
                    destination=additional_destination,
                    data=data,
                    mode=mode,
                    origin=str(staging_path),
                    additional=True,
                )
            )
        if not collected:
            continue

        by_root: dict[str, list[_CollectedGeneratedTemplate]] = {}
        for candidate in collected:
            existing_templates = by_root.setdefault(candidate.root_id, [])
            for existing in existing_templates:
                path_conflict = (
                    candidate.destination == existing.destination
                    or candidate.destination in existing.destination.parents
                    or existing.destination in candidate.destination.parents
                )
                if not path_conflict:
                    continue
                if candidate.additional and existing.additional:
                    log_event(
                        "GENERATED",
                        f"Conflict between additional generated templates for node "
                        f"{node_id} in root {candidate.root_id}: "
                        f"{existing.destination.as_posix()} and "
                        f"{candidate.destination.as_posix()}",
                        node=node_id,
                    )
                    raise ExportError(
                        f"Conflicting additional generated template destination for "
                        f"node {node_id} in root {candidate.root_id}: "
                        f"{existing.destination.as_posix()} and "
                        f"{candidate.destination.as_posix()}"
                    )
                if candidate.additional or existing.additional:
                    log_event(
                        "GENERATED",
                        f"Additional generated template conflicts with existing "
                        f"generated template for node {node_id}: "
                        f"{candidate.destination.as_posix()}",
                        node=node_id,
                    )
                    raise ExportError(
                        f"Additional generated template conflicts with existing "
                        f"generated template for node {node_id}: "
                        f"{candidate.destination.as_posix()}"
                    )
            existing_templates.append(candidate)

        used_storage: tuple[PurePosixPath, ...] = ()
        assigned: list[tuple[_CollectedGeneratedTemplate, PurePosixPath]] = []
        for selected in collected:
            storage = selected.destination
            if selected.additional and _storage_paths_conflict(storage, used_storage):
                index = 0
                while True:
                    namespace = (
                        PurePosixPath(".conansnap-generated-roots")
                        if index == 0
                        else PurePosixPath(f".conansnap-generated-roots-{index}")
                    )
                    candidate_storage = (
                        namespace / selected.root_id / selected.destination
                    )
                    if not _storage_paths_conflict(candidate_storage, used_storage):
                        storage = candidate_storage
                        break
                    index += 1
            elif _storage_paths_conflict(storage, used_storage):
                raise ExportError(
                    f"Conflicting generated template destination for node {node_id}: "
                    f"{selected.destination.as_posix()}"
                )
            used_storage = (*used_storage, storage)
            assigned.append((selected, storage))

        destination_root = derived_root / "generated" / node_id
        try:
            destination_root.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ExportError(
                f"Failed to create generated templates for {node_id}: {exc}"
            ) from exc
        entries: list[ReplayGeneratedEntry] = []
        text_files: list[ReplayGeneratedFile] = []
        for selected, storage in assigned:
            target = destination_root / storage
            transformed_data = selected.data
            text_format: GeneratedTextFormat | None = None
            try:
                text = selected.data.decode(encoding)
            except UnicodeDecodeError:
                if selected.additional:
                    raise ExportError(
                        f"Additional generated template is not valid text in "
                        f"{encoding}: {selected.origin}"
                    ) from None
                exclusions.ensure_clean_bytes(
                    selected.data, f"generated template {target} for node {node_id}"
                )
                if _binary_contains_registered_root(
                    selected.data, encoding, registry
                ):
                    raise ExportError(
                        f"Binary generated template contains a registered path: {target}"
                    ) from None
            else:
                if "\0" in text:
                    if selected.additional:
                        raise ExportError(
                            f"Additional generated template is binary: {selected.origin}"
                        )
                    exclusions.ensure_clean_bytes(
                        selected.data, f"generated template {target} for node {node_id}"
                    )
                    if _binary_contains_registered_root(
                        selected.data, encoding, registry
                    ):
                        raise ExportError(
                            f"Binary generated template contains a registered path: {target}"
                        )
                else:
                    text_format = _generated_format(
                        Path(selected.destination.as_posix()), text
                    )
                    try:
                        rewritten = exclusions.rewrite_generated_text(
                            text,
                            text_format,
                            f"generated template {target} for node {node_id}",
                        )
                        transformed = _relocate_generated_text(
                            rewritten, text_format, registry, node_id
                        )
                        exclusions.ensure_clean_text(
                            transformed,
                            f"generated template {target} for node {node_id}",
                        )
                    except ExportError as exc:
                        raise ExportError(
                            f"Failed to relocate generated template {target} for "
                            f"node {node_id}: {exc}"
                        ) from exc
                    if transformed != text:
                        try:
                            transformed_data = transformed.encode(encoding)
                        except UnicodeEncodeError as exc:
                            raise ExportError(
                                f"Failed to encode generated template {target}: {exc}"
                            ) from exc
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(transformed_data)
                target.chmod(selected.mode)
            except OSError as exc:
                raise ExportError(
                    f"Failed to write generated template {target}: {exc}"
                ) from exc
            entries.append(
                ReplayGeneratedEntry(
                    storage_path=storage,
                    destination=selected.destination,
                    root_id=selected.root_id,
                    format=text_format,
                )
            )
            log_event(
                "GENERATED",
                f"Relocated generated template for node {node_id}: "
                f"{selected.origin} -> root={selected.root_id} "
                f"destination={selected.destination.as_posix()} "
                f"storage={storage.as_posix()} format={text_format or 'binary'}",
                node=node_id,
            )
            if text_format is not None:
                text_files.append(
                    ReplayGeneratedFile(selected.destination, text_format)
                )
        relocated[node_id] = _RelocatedGenerated(
            destination_root, tuple(entries), tuple(text_files)
        )
    return relocated


def _install_build_roots(
    capture: RawCapture,
    registry: RootRegistry,
    kinds: dict[str, str],
) -> set[str]:
    roots: set[str] = set()
    for operation in capture.operations:
        if isinstance(operation, FileOperation):
            continue
        if not operation.node.consumer or kinds.get(operation.operation_id) != "install":
            continue
        build_root = cmake_build_root(operation, "install")
        located = registry.relocate_with_root(
            build_root, preferred_node_id=operation.node.stable_id
        )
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
    exclusions: ExternalToolExclusions,
    config_environment: dict[str, str],
    host_environment: dict[str, str],
) -> ReplayCommand:
    node_id = operation.node.stable_id
    context = f"operation {operation.operation_id} of node {operation.node.reference}"
    rewritten_command = exclusions.rewrite_command(
        operation.command,
        shell=operation.shell,
        context=context,
        cwd=operation.cwd,
    )
    if operation.shell:
        command = relocate_shell_text(rewritten_command, registry, node_id)
    else:
        command = registry.relocate_path(
            Path(rewritten_command), preferred_node_id=node_id
        )
    if operation.shell and operation.node.consumer and kind == "configure":
        build_root = cmake_build_root(operation, kind)
        located = registry.relocate_with_root(
            build_root, preferred_node_id=node_id
        )
        if located is not None and located.root.identifier in install_roots:
            command = append_install_prefix(command)
    if operation.shell and operation.node.consumer and kind == "install":
        command = relocate_install_prefix(command)
    cwd_value = exclusions.check_cwd(operation.cwd, context)
    replay = ReplayCommand(
        original_operation_id=operation.operation_id,
        command=command,
        cwd=registry.relocate_path(Path(cwd_value), preferred_node_id=node_id),
        environment=replay_environment(
            operation.environment,
            registry,
            platform,
            node_id,
            config_environment=config_environment,
            exclusions=exclusions,
            host_environment=host_environment,
            explicit_environment=operation.explicit_environment,
        ),
        shell=operation.shell,
        scope=operation.scope,
        ignore_errors=operation.ignore_errors,
        quiet=operation.quiet,
        return_code=operation.return_code,
        cpack=kind == "cpack",
        install=kind == "install",
    )
    exclusions.ensure_clean_operation(replay, context)
    return replay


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
    exclusions = build_external_tool_exclusions(
        list(loaded.config.external_tools.exclude),
        merged_nodes,
        capture.package_aliases,
        platform,
    )
    for excluded_node_id in sorted(exclusions.excluded_node_ids):
        excluded_node = merged_nodes.get(excluded_node_id)
        reference = excluded_node.reference if excluded_node is not None else excluded_node_id
        reason = (
            f"package={excluded_node.package_folder}"
            if excluded_node is not None and excluded_node.package_folder
            else "configured external tool"
        )
        log_event(
            "EXCLUSION",
            f"Excluded node {excluded_node_id} ({reference}): {reason}",
            node=excluded_node_id,
        )
    for tool in exclusions.tools:
        log_event(
            "EXCLUSION",
            f"Excluded tool package {tool.name} ({tool.node_id}) roots="
            f"{[str(root.canonical) for root in tool.roots]}",
            node=tool.node_id,
        )
    active_operations = [
        operation
        for operation in capture.operations
        if operation.node.stable_id not in exclusions.excluded_node_ids
        and operation.phase in {"build", "package"}
    ]
    replay_node_ids = {operation.node.stable_id for operation in active_operations}
    log_event(
        "PLAN",
        f"Active replay nodes={sorted(replay_node_ids)} "
        f"active_operations={len(active_operations)}",
    )
    nodes = {node_id: node for node_id, node in merged_nodes.items() if node_id in replay_node_ids}
    for operation in capture.operations:
        if operation.node.stable_id in exclusions.excluded_node_ids:
            continue
        if operation.node.stable_id not in nodes:
            raise ExportError(
                f"Operation {operation.operation_id} has no corresponding replay phase "
                f"for node {operation.node.stable_id}"
            )
    registry, snapshot_mappings, external_mappings, node_root_ids = _register_roots(
        loaded, layout, platform, nodes, capture.package_aliases
    )
    additional_generated = _validate_additional_generated(
        loaded, capture, replay_node_ids
    )
    host_environment = dict(os.environ)
    config_environment = prepare_config_environment(
        loaded.config.environment,
        registry,
        exclusions,
    )
    derived_root = layout.staging / "replay"
    try:
        derived_root.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        raise ExportError(f"Failed to create replay staging {derived_root}: {exc}") from exc
    generated = _relocate_generated(
        capture,
        registry,
        derived_root,
        replay_node_ids,
        exclusions,
        additional_generated,
        node_root_ids,
    )

    kinds = {
        operation.operation_id: command_kind(operation)
        for operation in active_operations
        if isinstance(operation, CommandOperation)
    }
    install_roots = _install_build_roots(capture, registry, kinds)
    replay_operations: dict[str, ReplayCommand | ReplayFileOperation] = {}
    for operation in active_operations:
        context = (
            f"operation {operation.operation_id} of node {operation.node.reference}"
        )
        if isinstance(operation, CommandOperation):
            replay_operations[operation.operation_id] = _relocate_command(
                operation,
                kinds[operation.operation_id],
                registry,
                platform,
                install_roots,
                exclusions,
                config_environment,
                host_environment,
            )
        else:
            exclusions.check_cwd(operation.cwd, context)
            rewritten_operation = exclusions.rewrite_file_operation(operation, context)
            replay_file = relocate_file_operation(rewritten_operation, registry)
            exclusions.ensure_clean_operation(replay_file, context)
            replay_operations[operation.operation_id] = replay_file
    if is_action_log_enabled():
        for operation in active_operations:
            replay_operation = replay_operations[operation.operation_id]
            if isinstance(replay_operation, ReplayCommand):
                detail = (
                    f"command={replay_operation.command!r} cwd={replay_operation.cwd} "
                    f"environment={replay_operation.environment}"
                )
            else:
                detail = (
                    f"api={replay_operation.api} cwd={replay_operation.cwd} "
                    f"parameters={replay_operation.parameters}"
                )
            log_event(
                "REPLAY",
                f"Relocated operation {operation.operation_id}: {detail}",
                node=operation.node.stable_id,
                phase=operation.phase,
                operation=operation.operation_id,
            )

    default_node_paths: dict[str, str] = {}
    for node_id in replay_node_ids:
        default_node_paths[node_id] = replay_environment(
            {},
            registry,
            platform,
            node_id,
            config_environment=config_environment,
            exclusions=exclusions,
            host_environment=host_environment,
        )["PATH"]
    template_paths: dict[str, str] = {}
    template_cwds: dict[str, str] = {}
    for node_id in replay_node_ids:
        node_operations = [
            operation
            for operation in active_operations
            if operation.node.stable_id == node_id
        ]
        if not node_operations:
            continue
        first_replay = replay_operations[node_operations[0].operation_id]
        template_cwds[node_id] = first_replay.cwd
        if isinstance(first_replay, ReplayCommand):
            template_paths[node_id] = first_replay.environment.get(
                "PATH",
                os.pathsep.join(path.as_posix() for path in platform.system_path()),
            )
        else:
            template_paths[node_id] = default_node_paths[node_id]
    for operation_id, replay_operation in list(replay_operations.items()):
        if isinstance(replay_operation, ReplayFileOperation):
            node_id = next(
                operation.node.stable_id
                for operation in active_operations
                if operation.operation_id == operation_id
            )
            replay_operations[operation_id] = replace(
                replay_operation,
                resolution_path=default_node_paths[node_id],
            )

    replay_nodes: dict[str, ReplayNode] = {}
    replay_preparations: list[ReplayPreparation] = []
    replay_phases: list[ReplayPhase] = []
    seen_phases: set[tuple[str, str]] = set()
    for event in capture.phase_events:
        if event.phase not in {"build", "package"}:
            continue
        node_id = event.node.stable_id
        if node_id not in replay_node_ids:
            continue
        phase_operations = tuple(
            replay_operations[operation.operation_id]
            for operation in active_operations
            if operation.node.stable_id == node_id and operation.phase == event.phase
        )
        if not phase_operations:
            continue
        phase_key = (node_id, event.phase)
        if phase_key in seen_phases:
            raise ExportError(f"Duplicate replay phase {event.phase} for node {node_id}")
        seen_phases.add(phase_key)
        if node_id not in capture.sources:
            raise ExportError(f"Frozen source is missing for replay node {node_id}")
        if node_id not in replay_nodes:
            root_ids = node_root_ids[node_id]
            source_root_id = root_ids.get("source")
            if source_root_id is None:
                raise ExportError(f"Source root is missing for replay node {node_id}")
            generated_template = generated.get(node_id)
            generators_root_id = (
                root_ids.get("generators") if generated_template is not None else None
            )
            replay_nodes[node_id] = ReplayNode(
                node=nodes[node_id],
                frozen_source=capture.sources[node_id],
                generated_source=generated_template.root if generated_template else None,
                generated_text_files=generated_template.text_files if generated_template else (),
                root_ids=root_ids,
                generated_files=generated_template.entries if generated_template else (),
            )
            replay_preparations.append(
                ReplayPreparation(
                    node_id,
                    source_root_id,
                    generators_root_id,
                    template_paths.get(node_id),
                    template_cwds.get(node_id),
                )
            )
        replay_phases.append(ReplayPhase(node_id, event.phase, phase_operations))

    artifact_plan = _artifact_plan(loaded, node_root_ids)
    log_event(
        "ARTIFACTS",
        f"Configured CPack artifact globs={list(artifact_plan.globs)} "
        f"build_roots={list(artifact_plan.build_roots)}",
    )
    log_event(
        "PLAN",
        f"Replay plan built: nodes={len(replay_nodes)} "
        f"preparations={len(replay_preparations)} phases={len(replay_phases)}",
    )
    return ReplayPlan(
        derived_root=derived_root,
        snapshot_roots=snapshot_mappings,
        external_roots=external_mappings,
        nodes=replay_nodes,
        preparations=tuple(replay_preparations),
        phases=tuple(replay_phases),
        system_path=os.pathsep.join(path.as_posix() for path in platform.system_path()),
        artifacts=artifact_plan,
        cleanup=loaded.config.cleanup,
    )
