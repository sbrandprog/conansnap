import json
import platform as platform_module
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import metadata
from pathlib import Path

from conansnap.config.loader import LoadedConfig
from conansnap.diagnostics.actions import (
    NULL_ACTION_LOG,
    ActionLog,
    activate_action_log,
    get_action_log,
)
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.platforms.base import PlatformAdapter

DEBUG_CONTEXT_FILENAME = "debug_context.json"


def _package_version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return "unknown"


def _conan_version() -> str:
    try:
        import conan

        return str(getattr(conan, "__version__", "unknown"))
    except Exception:
        return "unknown"


def _tool_versions(log: ActionLog) -> None:
    conan_executable = shutil.which("conan")
    log.event(
        "VERSIONS",
        f"conan: {_conan_version()} "
        f"({conan_executable or 'not found in PATH'})",
    )
    for name in ("cmake", "ninja", "cpack", "bash", "cc", "c++"):
        executable = shutil.which(name)
        if executable is None:
            log.event("VERSIONS", f"{name}: not found in PATH")
            continue
        version = "unknown"
        try:
            completed = subprocess.run(
                [executable, "--version"],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=5,
                check=False,
            )
            outputs = log.write_command_output(
                f"version-{name}", completed.stdout, completed.stderr
            )
            number = (completed.stdout or completed.stderr).strip().splitlines()
            if number:
                version = number[0].strip()
            references = ""
            if outputs is not None:
                references = f" stdout={outputs[0]} stderr={outputs[1]}"
            log.event(
                "VERSIONS",
                f"{name}: {version} ({executable}){references}",
            )
        except (OSError, subprocess.SubprocessError) as exc:
            log.event("VERSIONS", f"{name}: {executable} (version probe failed: {exc})")


class DebugSession:
    def __init__(self, action_log: ActionLog, root: Path | None) -> None:
        self.action_log = action_log
        self.root = root

    @property
    def enabled(self) -> bool:
        return self.root is not None

    def log_started(
        self,
        loaded: LoadedConfig,
        layout: ExportLayout,
        platform: PlatformAdapter,
    ) -> None:
        if not self.enabled:
            return
        self.action_log.event("EXPORT", f"Export started: {layout.export_id}")
        effective = {
            "config_path": str(loaded.path),
            "output": str(layout.output),
            "staging": str(layout.staging),
            "conan_home": str(layout.conan_home),
            "conan_home_explicit": layout.conan_home_is_explicit,
            "verify_root": str(layout.verify_root),
            "debug_base": str(layout.debug_base),
            "debug_root": str(layout.debug_root) if layout.debug_root else None,
            "configuration": loaded.config.model_dump(mode="json"),
        }
        self.action_log.event(
            "CONFIG",
            "Effective configuration:\n"
            + json.dumps(effective, ensure_ascii=False, indent=2),
        )
        self.action_log.event(
            "VERSIONS",
            "Runtime versions:\n"
            f"conansnap={_package_version('conansnap')}\n"
            f"python={sys.version.split()[0]} ({sys.version})\n"
            f"conan={_conan_version()}\n"
            f"os={platform_module.platform()}\n"
            f"platform={type(platform).__name__}",
        )
        _tool_versions(self.action_log)

    def log_finished(self, success: bool, duration: float) -> None:
        if not self.enabled:
            return
        status = "success" if success else "failure"
        self.action_log.event(
            "EXPORT",
            f"Export finished: status={status} duration={duration:.3f}s",
        )

    def log_exception(self, exc: BaseException) -> None:
        self.action_log.log_exception(exc)

    def write_verify_log(self, run_number: int, content: str) -> Path | None:
        if not self.enabled:
            return None
        return self.action_log.write_bundle_file(
            f"verify/run-{run_number}.log", content
        )


@contextmanager
def open_debug_session(
    loaded: LoadedConfig,
    layout: ExportLayout,
    platform: PlatformAdapter,
) -> Iterator[DebugSession]:
    if layout.debug_root is None:
        with activate_action_log(NULL_ACTION_LOG):
            yield DebugSession(NULL_ACTION_LOG, None)
        return
    try:
        layout.debug_base.mkdir(parents=True, exist_ok=True)
        layout.debug_root.mkdir(exist_ok=False)
    except OSError as exc:
        raise ExportError(
            f"Failed to create debug directory {layout.debug_root}: {exc}"
        ) from exc
    log = ActionLog(
        layout.debug_root / "actions.log",
        layout.export_id,
        bundle_root=layout.debug_root,
    )
    log.event("DEBUG", f"Debug bundle created at {layout.debug_root}")
    session = DebugSession(log, layout.debug_root)
    with activate_action_log(log):
        try:
            yield session
        finally:
            log.close()


def write_child_debug_context(staging_root: Path) -> None:
    log = get_action_log()
    if not log.enabled or log.path is None or log.bundle_root is None:
        return
    payload = {
        "log_path": str(log.path),
        "export_id": log.export_id,
        "bundle_root": str(log.bundle_root),
    }
    path = staging_root / DEBUG_CONTEXT_FILENAME
    try:
        path.write_text(
            json.dumps(payload, ensure_ascii=True),
            encoding="utf-8",
        )
    except OSError as exc:
        log.event(
            "DEBUG",
            f"Failed to write debug child context {path}: {exc}",
            track=False,
        )


def open_child_action_log(staging_root: Path) -> ActionLog:
    path = staging_root / DEBUG_CONTEXT_FILENAME
    if not path.is_file():
        return NULL_ACTION_LOG
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        log_path = Path(record["log_path"])
        export_id = str(record["export_id"])
        bundle_root = Path(record["bundle_root"])
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ExportError(f"Failed to read debug child context {path}: {exc}") from exc
    return ActionLog(
        log_path,
        export_id,
        bundle_root=bundle_root,
        append=True,
    )
