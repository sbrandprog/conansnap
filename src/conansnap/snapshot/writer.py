import shutil
from pathlib import Path

from conansnap.capture.cleanup.engine import cleanup_tree
from conansnap.capture.staging import ensure_no_symlinks
from conansnap.diagnostics.actions import log_event
from conansnap.errors import ExportError
from conansnap.model.replay import ReplayPlan
from conansnap.snapshot.bash import render_build_script


def _copy_tree(source: Path, destination: Path, description: str) -> None:
    if not source.is_dir():
        raise ExportError(f"{description} is not a directory: {source}")
    ensure_no_symlinks(source, description)
    try:
        shutil.copytree(source, destination)
    except OSError as exc:
        raise ExportError(f"Failed to copy {description} {source}: {exc}") from exc


def write_snapshot(plan: ReplayPlan, output: Path) -> Path:
    log_event("SNAPSHOT", f"Generating snapshot at {output}")
    script = render_build_script(plan)
    log_event(
        "SNAPSHOT",
        f"Rendered build.sh with {len(plan.nodes)} node(s), "
        f"{len(plan.phases)} phase(s), {len(plan.preparations)} preparation(s)",
    )
    for node_id, node in plan.nodes.items():
        if node_id != node.identifier:
            raise ExportError(f"Replay node key does not match its stable identity: {node_id}")
        if not node.frozen_source.is_dir():
            raise ExportError(f"Frozen source is not a directory for node {node_id}")
        ensure_no_symlinks(node.frozen_source, f"Frozen source for node {node_id}")
        if node.generated_source is not None:
            if not node.generated_source.is_dir():
                raise ExportError(f"Generated source is not a directory for node {node_id}")
            ensure_no_symlinks(node.generated_source, f"Generated source for node {node_id}")

    try:
        output.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ExportError(f"Failed to create snapshot output {output}: {exc}") from exc
    for node_id, node in plan.nodes.items():
        source_destination = output / "sources" / node_id
        log_event(
            "SNAPSHOT",
            f"Copying frozen source for node {node_id}: "
            f"{node.frozen_source} -> {source_destination}",
            node=node_id,
        )
        _copy_tree(
            node.frozen_source,
            source_destination,
            f"Frozen source for node {node_id}",
        )
        if plan.cleanup is not None:
            cleanup_tree(source_destination, plan.cleanup, node.node)
        if node.generated_source is not None:
            generated_destination = output / "generated" / node_id
            log_event(
                "SNAPSHOT",
                f"Copying generated templates for node {node_id}: "
                f"{node.generated_source} -> {generated_destination}",
                node=node_id,
            )
            _copy_tree(
                node.generated_source,
                generated_destination,
                f"Generated source for node {node_id}",
            )

    script_path = output / "build.sh"
    try:
        script_path.write_text(script, encoding="utf-8", newline="\n")
        script_path.chmod(0o755)
    except OSError as exc:
        raise ExportError(f"Failed to write snapshot runner {script_path}: {exc}") from exc
    log_event(
        "SNAPSHOT",
        f"Snapshot written to {output}; build.sh={len(script)} characters",
    )
    return output
