from pathlib import Path, PurePosixPath

from conansnap.capture.cleanup.rules import (
    active_cleaners,
    resolve_cleanup,
)
from conansnap.capture.staging import ensure_no_symlinks
from conansnap.config.models import CleanupConfig
from conansnap.diagnostics.actions import log_event
from conansnap.errors import ExportError
from conansnap.matching import PathMatcher
from conansnap.model.graph import NodeContext


def _is_allowlisted(
    relative_path: PurePosixPath,
    allowlist: tuple[PathMatcher, ...],
) -> bool:
    if not allowlist:
        return False
    candidate = relative_path
    while candidate != PurePosixPath("."):
        if any(matcher.matches(candidate.as_posix()) for matcher in allowlist):
            return True
        candidate = candidate.parent
    return False


def cleanup_tree(root: Path, config: CleanupConfig, node: NodeContext) -> None:
    if root.is_symlink() or not root.is_dir():
        raise ExportError(f"Cleanup root is not a directory: {root}")
    ensure_no_symlinks(root, f"Source tree for cleanup of {node.reference}")
    try:
        settings = resolve_cleanup(config, node)
    except ValueError as exc:
        raise ExportError(
            f"Invalid cleanup configuration for {node.reference}: {exc}"
        ) from exc
    log_event(
        "CLEANUP",
        f"Cleanup root {root} for {node.reference}: enabled={settings.enabled} "
        f"builtins={sorted(settings.builtins)} "
        f"rules={[getattr(rule, 'pattern', repr(rule)) for rule in settings.rules]} "
        f"allowlist="
        f"{[getattr(pattern, 'pattern', repr(pattern)) for pattern in settings.allowlist]}",
        node=node.stable_id,
    )
    if not settings.enabled:
        return
    cleaners = active_cleaners(settings)
    allowlist = settings.allowlist

    def walk(
        current: Path,
        relative: PurePosixPath,
        remove_all: bool = False,
    ) -> None:
        try:
            entries = sorted(current.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            raise ExportError(
                f"Failed to inspect cleanup directory {current}: {exc}"
            ) from exc
        for entry in entries:
            child_relative = relative / entry.name
            if entry.is_symlink():
                raise ExportError(
                    f"Cleanup encountered a symbolic link in {node.reference}: {entry}"
                )
            if _is_allowlisted(child_relative, allowlist):
                log_event(
                    "CLEANUP",
                    f"Preserved allowlisted path {child_relative.as_posix()}",
                    node=node.stable_id,
                )
                continue
            try:
                is_dir = entry.is_dir()
                if is_dir:
                    directory_matches = remove_all or any(
                        cleaner.matches(child_relative, True)
                        for cleaner in cleaners
                    )
                    walk(entry, child_relative, directory_matches)
                    if not any(entry.iterdir()):
                        entry.rmdir()
                        log_event(
                            "CLEANUP",
                            f"Removed empty directory {child_relative.as_posix()}",
                            node=node.stable_id,
                        )
                elif remove_all or any(
                    cleaner.matches(child_relative, False)
                    for cleaner in cleaners
                ):
                    entry.unlink()
                    log_event(
                        "CLEANUP",
                        f"Removed file {child_relative.as_posix()}",
                        node=node.stable_id,
                    )
            except OSError as exc:
                log_event(
                    "CLEANUP",
                    f"Cleanup failed at {child_relative.as_posix()}: {exc}",
                    node=node.stable_id,
                )
                raise ExportError(
                    f"Failed to apply cleanup rule in {node.reference} "
                    f"at {child_relative}: {exc}"
                ) from exc

    walk(root, PurePosixPath())
