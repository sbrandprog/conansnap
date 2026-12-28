import os
import re
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from conansnap.errors import ExportError

_SAFE_LABEL = re.compile(r"[^A-Za-z0-9_.-]+")


class ActionLog:
    def __init__(
        self,
        path: Path | None,
        export_id: str = "",
        *,
        bundle_root: Path | None = None,
        append: bool = False,
    ) -> None:
        self.path = path
        self.export_id = export_id
        self.bundle_root = bundle_root
        self.enabled = path is not None
        self._descriptor: int | None = None
        self._last_action = "no action recorded"
        self._command_sequence = 0
        if path is not None:
            try:
                if not append:
                    truncate_descriptor = os.open(
                        path,
                        os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                        0o644,
                    )
                    os.close(truncate_descriptor)
                self._descriptor = os.open(
                    path,
                    os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                    0o644,
                )
            except OSError as exc:
                raise ExportError(
                    f"Failed to open debug action log {path}: {exc}"
                ) from exc

    def _write(self, data: bytes) -> None:
        descriptor = self._descriptor
        if descriptor is None:
            return
        offset = 0
        try:
            while offset < len(data):
                written = os.write(descriptor, data[offset:])
                if written <= 0:
                    raise OSError("short write")
                offset += written
        except OSError:
            return

    def event(
        self,
        category: str,
        message: str,
        *,
        node: str | None = None,
        phase: str | None = None,
        operation: str | None = None,
        track: bool = True,
    ) -> None:
        if not self.enabled:
            return
        timestamp = datetime.now(UTC).isoformat(timespec="milliseconds")
        context = [f"export={self.export_id}"] if self.export_id else []
        if node:
            context.append(f"node={node}")
        if phase:
            context.append(f"phase={phase}")
        if operation:
            context.append(f"operation={operation}")
        prefix = f"{timestamp} [{' '.join(context)}] [{category}] " if context else (
            f"{timestamp} [{category}] "
        )
        lines = message.splitlines() or [""]
        rendered = [f"{prefix}{lines[0]}"]
        rendered.extend(f"    {line}" for line in lines[1:])
        if track and category != "ERROR":
            self._last_action = (
                f"{category}: {lines[0]}"
                + (f" (node={node})" if node else "")
                + (f" (phase={phase})" if phase else "")
                + (f" (operation={operation})" if operation else "")
            )
            if len(self._last_action) > 2000:
                self._last_action = self._last_action[:2000] + "..."
        self._write(("\n".join(rendered) + "\n").encode("utf-8", errors="replace"))

    def log_exception(
        self,
        exc: BaseException,
        *,
        node: str | None = None,
        phase: str | None = None,
        operation: str | None = None,
    ) -> None:
        if not self.enabled:
            return
        try:
            trace = "".join(
                traceback.format_exception(type(exc), exc, exc.__traceback__)
            ).rstrip()
            self.event(
                "ERROR",
                f"{type(exc).__name__}: {exc}\n"
                f"Last action: {self._last_action}\n"
                f"Traceback:\n{trace}",
                node=node,
                phase=phase,
                operation=operation,
            )
        except Exception:
            return

    def write_command_output(
        self,
        label: str,
        stdout: str,
        stderr: str,
    ) -> tuple[Path, Path] | None:
        if not self.enabled or self.bundle_root is None:
            return None
        self._command_sequence += 1
        safe = _SAFE_LABEL.sub("-", label).strip("-") or "command"
        stem = f"{self._command_sequence:03d}-{safe[:60]}"
        stdout_path = self.bundle_root / "commands" / f"{stem}.stdout.txt"
        stderr_path = self.bundle_root / "commands" / f"{stem}.stderr.txt"
        try:
            directory = stdout_path.parent
            os.makedirs(directory, exist_ok=True)
            self._write_file(stdout_path, stdout.encode("utf-8", errors="replace"))
            self._write_file(stderr_path, stderr.encode("utf-8", errors="replace"))
        except OSError:
            return None
        return stdout_path, stderr_path

    def write_bundle_file(
        self,
        relative_path: str,
        content: str,
        *,
        append: bool = False,
    ) -> Path | None:
        if not self.enabled or self.bundle_root is None:
            return None
        relative = Path(relative_path)
        if relative.is_absolute() or any(part == ".." for part in relative.parts):
            raise ExportError(f"Unsafe debug bundle path: {relative_path}")
        path = self.bundle_root / relative
        try:
            os.makedirs(path.parent, exist_ok=True)
            flags = os.O_WRONLY | os.O_CREAT
            flags |= os.O_APPEND if append else os.O_TRUNC
            descriptor = os.open(path, flags, 0o644)
            try:
                data = content.encode("utf-8", errors="replace")
                offset = 0
                while offset < len(data):
                    written = os.write(descriptor, data[offset:])
                    if written <= 0:
                        raise OSError("short write")
                    offset += written
            finally:
                os.close(descriptor)
        except OSError:
            return None
        return path

    def _write_file(self, path: Path, data: bytes) -> None:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
        try:
            offset = 0
            while offset < len(data):
                written = os.write(descriptor, data[offset:])
                if written <= 0:
                    raise OSError("short write")
                offset += written
        finally:
            os.close(descriptor)

    def close(self) -> None:
        descriptor = self._descriptor
        self._descriptor = None
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass


NULL_ACTION_LOG = ActionLog(None)
_current_action_log = NULL_ACTION_LOG


def get_action_log() -> ActionLog:
    return _current_action_log


def is_action_log_enabled() -> bool:
    return _current_action_log.enabled


@contextmanager
def activate_action_log(log: ActionLog) -> Iterator[ActionLog]:
    global _current_action_log
    previous = _current_action_log
    _current_action_log = log
    try:
        yield log
    finally:
        _current_action_log = previous


def log_event(
    category: str,
    message: str,
    *,
    node: str | None = None,
    phase: str | None = None,
    operation: str | None = None,
    track: bool = True,
) -> None:
    _current_action_log.event(
        category,
        message,
        node=node,
        phase=phase,
        operation=operation,
        track=track,
    )
