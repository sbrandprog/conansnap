import shlex
from importlib.resources import files
from pathlib import PurePosixPath

from conansnap.errors import ExportError
from conansnap.model.replay import ReplayCommand, ReplayPlan, ReplayPreparation

_RESOURCES = ("common.sh", "operations.sh", "environment.sh", "artifacts.sh")


def _resource(name: str) -> str:
    try:
        return files("conansnap.resources").joinpath("bash", name).read_text(encoding="utf-8")
    except OSError as exc:
        raise ExportError(f"Failed to read Bash resource {name}: {exc}") from exc


def _flag(value: bool) -> str:
    return "1" if value else "0"


def _relative_path(path: PurePosixPath, description: str) -> str:
    if path.is_absolute() or not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        raise ExportError(f"Unsafe {description}: {path}")
    return path.as_posix()


def _validate_preparation(plan: ReplayPlan, preparation: ReplayPreparation) -> None:
    snapshot_ids = {mapping.identifier for mapping in plan.snapshot_roots}
    if preparation.node_id not in plan.nodes:
        raise ExportError(f"Preparation references unknown node {preparation.node_id}")
    if preparation.source_root_id not in snapshot_ids:
        raise ExportError(
            f"Preparation references unknown source root {preparation.source_root_id}"
        )
    node = plan.nodes[preparation.node_id]
    if preparation.generators_root_id is None:
        if node.generated_source is not None:
            raise ExportError(f"Generated destination is missing for node {preparation.node_id}")
    else:
        if preparation.generators_root_id not in snapshot_ids:
            raise ExportError(
                "Preparation references unknown generators root "
                f"{preparation.generators_root_id}"
            )
        if node.generated_source is None:
            raise ExportError(f"Generated templates are missing for node {preparation.node_id}")


def _render_preparation(plan: ReplayPlan, preparation: ReplayPreparation) -> str:
    _validate_preparation(plan, preparation)
    node = plan.nodes[preparation.node_id]
    arguments = [
        "conansnap_prepare_node",
        shlex.quote(preparation.node_id),
        shlex.quote(preparation.source_root_id),
        shlex.quote(preparation.generators_root_id or ""),
    ]
    for generated_file in node.generated_text_files:
        if generated_file.format not in {"plain", "shell", "cmake", "json"}:
            raise ExportError(
                f"Unsupported generated template format for {preparation.node_id}: "
                f"{generated_file.format}"
            )
        arguments.append(shlex.quote(generated_file.format))
        arguments.append(
            shlex.quote(_relative_path(generated_file.path, "generated template path"))
        )
    return " ".join(arguments) + " || exit $?"


def _render_command(command: ReplayCommand) -> str:
    expected_status = command.return_code
    if expected_status < 0:
        expected_status = 128 - expected_status
    arguments = [
        "conansnap_run_command",
        shlex.quote(command.original_operation_id),
        str(expected_status),
        _flag(command.shell),
        _flag(command.quiet),
        _flag(command.cpack),
        _flag(command.ignore_errors),
        shlex.quote(command.cwd),
        shlex.quote(command.command),
    ]
    arguments.extend(
        shlex.quote(f"{name}={value}") for name, value in sorted(command.environment.items())
    )
    return " ".join(arguments) + " || exit $?"


def _render_artifacts(plan: ReplayPlan) -> str:
    snapshot_ids = {mapping.identifier for mapping in plan.snapshot_roots}
    if "out-artifact" not in snapshot_ids:
        raise ExportError("Snapshot root mapping out-artifact is missing")
    arguments = ["conansnap_collect_artifacts"]
    arguments.extend(shlex.quote(root) for root in plan.artifacts.build_roots)
    arguments.append("--")
    arguments.extend(shlex.quote(pattern) for pattern in plan.artifacts.globs)
    return " ".join(arguments) + " || exit $?"


def render_build_script(plan: ReplayPlan) -> str:
    lines = [
        "#!/usr/bin/env bash",
        f"CONANSNAP_SYSTEM_PATH={shlex.quote(plan.system_path)}",
        _resource(_RESOURCES[0]).rstrip("\n"),
    ]
    for mapping in plan.snapshot_roots:
        path = _relative_path(mapping.snapshot_path, "snapshot root mapping")
        lines.append(
            f"CONANSNAP_SNAPSHOT_PATHS[{shlex.quote(mapping.identifier)}]={shlex.quote(path)}"
        )
    for external_mapping in plan.external_roots:
        lines.append(
            "CONANSNAP_EXTERNAL_ROOTS"
            f"[{shlex.quote(external_mapping.identifier)}]="
            f"{shlex.quote(str(external_mapping.original_root))}"
        )
    for resource in _RESOURCES[1:]:
        lines.append(_resource(resource).rstrip("\n"))
    lines.append("conansnap_initialize_roots || exit $?")
    lines.append("conansnap_reset || exit $?")

    preparations = {preparation.node_id: preparation for preparation in plan.preparations}
    if len(preparations) != len(plan.preparations):
        raise ExportError("Duplicate node preparation in replay plan")
    prepared: set[str] = set()
    for phase in plan.phases:
        if phase.node_id not in plan.nodes:
            raise ExportError(f"Replay phase references unknown node {phase.node_id}")
        preparation = preparations.get(phase.node_id)
        if preparation is not None and phase.node_id not in prepared:
            lines.append(_render_preparation(plan, preparation))
            prepared.add(phase.node_id)
        lines.extend(_render_command(command) for command in phase.operations)
    lines.append(_render_artifacts(plan))
    lines.append("exit 0")
    return "\n\n".join(lines) + "\n"
