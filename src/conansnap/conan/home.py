import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from conansnap.conan.commands import ConanCommandRunner
from conansnap.config.loader import LoadedConfig
from conansnap.config.models import ConanHomeConfig
from conansnap.diagnostics.actions import log_event
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.model.capture import RawCapture
from conansnap.platforms.base import PlatformAdapter, PlatformLock

HOME_MARKER = "__conansnap_home__"
_HOOK_PREFIX = "hook_conansnap_"
_EXPORT_HOOK_NAME = re.compile(r"hook_conansnap_[0-9a-f]{32}\.py")


def _absolute(path: Path) -> Path:
    return Path(os.path.abspath(path))


def _write_exclusive(path: Path, data: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        offset = 0
        while offset < len(data):
            written = os.write(descriptor, data[offset:])
            if written == 0:
                raise OSError(f"Failed to write complete file {path}")
            offset += written
    finally:
        os.close(descriptor)


def _error_text(error: BaseException) -> str:
    return str(error) or type(error).__name__


@dataclass
class ConanHomeSession:
    path: Path
    runner: ConanCommandRunner
    export_id: str = "session"
    lock: PlatformLock | None = None
    initialized_now: bool = False
    temporary_paths: list[Path] = field(default_factory=list)
    build_results_pending: bool = field(default=False, init=False)

    @property
    def marker(self) -> Path:
        return self.path / HOME_MARKER

    @property
    def _tracing_hook_path(self) -> Path:
        return self.path / "extensions" / "hooks" / f"{_HOOK_PREFIX}{self.export_id}.py"

    def _confine_temporary_path(self, path: Path, *, for_removal: bool = False) -> Path:
        home = _absolute(self.path)
        temporary_path = _absolute(path if path.is_absolute() else home / path)
        try:
            temporary_path.relative_to(home)
        except ValueError as exc:
            raise ExportError(f"Temporary CONAN_HOME path is outside home: {path}") from exc
        marker = home / HOME_MARKER
        if temporary_path == home or temporary_path == marker:
            raise ExportError(f"Refusing to register protected CONAN_HOME path: {path}")
        try:
            resolved_home = home.resolve(strict=True)
            resolved_parent = temporary_path.parent.resolve(strict=False)
            resolved_path = temporary_path.resolve(strict=False)
            resolved_marker = marker.resolve(strict=False)
        except (OSError, RuntimeError) as exc:
            raise ExportError(
                f"Failed to validate temporary CONAN_HOME path {temporary_path}: {exc}"
            ) from exc
        try:
            resolved_parent.relative_to(resolved_home)
            if not for_removal:
                resolved_path.relative_to(resolved_home)
        except ValueError as exc:
            raise ExportError(f"Temporary CONAN_HOME path is outside home: {path}") from exc
        if not for_removal and resolved_path in {resolved_home, resolved_marker}:
            raise ExportError(f"Refusing to register protected CONAN_HOME path: {path}")
        return temporary_path

    def _append_temporary_path(self, path: Path) -> None:
        if path not in self.temporary_paths:
            self.temporary_paths.append(path)

    def _forget_temporary_path(self, path: Path) -> None:
        self.temporary_paths = [registered for registered in self.temporary_paths if registered != path]

    def _validate_marker(self) -> None:
        if self.marker.is_symlink():
            raise ExportError(f"CONAN_HOME marker must not be a symbolic link: {self.marker}")
        if self.marker.exists() and not self.marker.is_file():
            raise ExportError(f"CONAN_HOME marker is not a file: {self.marker}")

    def initialize(self, config: ConanHomeConfig) -> None:
        self._validate_marker()
        if self.marker.exists():
            log_event("CONAN_HOME", f"Reusing initialized CONAN_HOME {self.path}")
            self.initialized_now = False
            return
        log_event("CONAN_HOME", f"Initializing CONAN_HOME {self.path}")
        for source in config.config_install:
            arguments = ["config", "install", source.source, "--type", source.type]
            if source.args is not None:
                arguments.extend(["--args", source.args])
            self.runner.run(arguments, self.path)
        self._validate_marker()
        try:
            _write_exclusive(self.marker, b"")
        except OSError as exc:
            raise ExportError(f"Failed to create CONAN_HOME marker {self.marker}: {exc}") from exc
        self.initialized_now = True
        log_event("CONAN_HOME", f"CONAN_HOME initialized at {self.path}")

    def _hook_source(self) -> bytes:
        hook_source = resources.files("conansnap.resources").joinpath("hooks/hook_conansnap.py")
        try:
            return hook_source.read_bytes()
        except OSError as exc:
            raise ExportError(f"Failed to read conansnap tracing hook resource: {exc}") from exc

    def _stale_hook_candidates(self) -> list[Path]:
        hooks_path = self.path / "extensions" / "hooks"
        home = _absolute(self.path)
        try:
            resolved_home = home.resolve(strict=True)
            resolved_hooks = _absolute(hooks_path).resolve(strict=False)
            resolved_hooks.relative_to(resolved_home)
        except ValueError as exc:
            raise ExportError(f"CONAN_HOME hooks directory is outside home: {hooks_path}") from exc
        except (OSError, RuntimeError) as exc:
            raise ExportError(f"Failed to validate CONAN_HOME hooks directory {hooks_path}: {exc}") from exc
        if not hooks_path.exists():
            return []
        if not hooks_path.is_dir():
            raise ExportError(f"CONAN_HOME hooks path is not a directory: {hooks_path}")
        try:
            entries = sorted(hooks_path.iterdir(), key=lambda path: path.name)
        except OSError as exc:
            raise ExportError(f"Failed to inspect CONAN_HOME hooks directory {hooks_path}: {exc}") from exc
        source: bytes | None = None
        candidates: list[Path] = []
        for entry in entries:
            if _EXPORT_HOOK_NAME.fullmatch(entry.name) is not None:
                candidates.append(entry)
                continue
            if not entry.name.startswith(_HOOK_PREFIX) or entry.suffix != ".py":
                continue
            if entry.is_symlink() or not entry.is_file():
                continue
            if source is None:
                source = self._hook_source()
            try:
                owned = entry.read_bytes() == source
            except OSError as exc:
                raise ExportError(f"Failed to inspect stale CONAN_HOME hook {entry}: {exc}") from exc
            if owned:
                candidates.append(entry)
        return candidates

    def reconcile_stale_hooks(self) -> None:
        failures: list[str] = []
        for path in self._stale_hook_candidates():
            try:
                temporary_path = self._confine_temporary_path(
                    path,
                    for_removal=path.is_symlink(),
                )
                self._append_temporary_path(temporary_path)
                self._remove_temporary_path(temporary_path)
            except BaseException as exc:
                failures.append(f"{path}: {_error_text(exc)}")
            else:
                self._forget_temporary_path(temporary_path)
                log_event("CONAN_HOME", f"Removed stale exporter hook {path}", track=False)
        if failures:
            details = "\n".join(f"- {failure}" for failure in failures)
            raise ExportError(
                f"Failed to reconcile stale CONAN_HOME hooks in {self.path}:\n{details}"
            )

    def install_tracing_hook(self) -> Path:
        self.reconcile_stale_hooks()
        hook_path = self._tracing_hook_path
        log_event("CONAN_HOME", f"Installing tracing hook {hook_path}")
        self.register_temporary_path(hook_path)
        source = self._hook_source()
        if hook_path.is_symlink():
            raise ExportError(f"Tracing hook must not be a symbolic link: {hook_path}")
        if hook_path.exists():
            if not hook_path.is_file():
                raise ExportError(f"Tracing hook path is not a file: {hook_path}")
            try:
                if hook_path.read_bytes() == source:
                    return hook_path
            except OSError as exc:
                raise ExportError(f"Failed to inspect tracing hook {hook_path}: {exc}") from exc
            raise ExportError(f"Refusing to overwrite non-exporter tracing hook: {hook_path}")
        try:
            hook_path.parent.mkdir(parents=True, exist_ok=True)
            self.register_temporary_path(hook_path)
            _write_exclusive(hook_path, source)
        except OSError as exc:
            raise ExportError(f"Failed to install tracing hook {hook_path}: {exc}") from exc
        return hook_path

    def register_temporary_path(self, path: Path) -> None:
        self._append_temporary_path(self._confine_temporary_path(path))

    def register_build_results(self, capture: RawCapture | Path | None = None) -> None:
        if isinstance(capture, RawCapture):
            staging_root = capture.staging_root
        elif isinstance(capture, Path):
            staging_root = capture
        elif capture is None:
            staging_root = None
        else:
            raise TypeError("Build results require RawCapture, a staging path, or None")
        self.build_results_pending = True
        origin = f" from {staging_root}" if staging_root is not None else ""
        log_event("CONAN_HOME", f"Registered Conan build results{origin} for cleanup")

    def _remove_temporary_path(self, path: Path) -> None:
        temporary_path = self._confine_temporary_path(path, for_removal=True)
        if temporary_path.is_symlink():
            temporary_path.unlink(missing_ok=True)
        elif temporary_path.exists() and not temporary_path.is_dir():
            temporary_path.unlink(missing_ok=True)
        elif temporary_path.is_dir():
            if any(temporary_path.iterdir()):
                raise ExportError(f"Temporary CONAN_HOME directory is not empty: {temporary_path}")
            temporary_path.rmdir()

    def cleanup(self) -> None:
        log_event(
            "CONAN_HOME",
            f"Cleaning temporary files in CONAN_HOME {self.path}",
            track=False,
        )
        failures: list[str] = []
        for path in reversed(tuple(self.temporary_paths)):
            try:
                self._remove_temporary_path(path)
            except BaseException as exc:
                failures.append(f"{path}: {_error_text(exc)}")
            else:
                self._forget_temporary_path(path)
        if self.build_results_pending:
            try:
                self.runner.run(["cache", "clean", "--source", "--build", "--temp"], self.path)
            except BaseException as exc:
                failures.append(f"Conan build results: {_error_text(exc)}")
            else:
                self.build_results_pending = False
        if failures:
            details = "\n".join(f"- {failure}" for failure in failures)
            message = f"Failed to clean CONAN_HOME {self.path}:\n{details}"
            log_event("CONAN_HOME", message)
            raise ExportError(message)
        log_event(
            "CONAN_HOME",
            f"CONAN_HOME cleanup complete for {self.path}",
            track=False,
        )


def _ensure_home_root(path: Path) -> None:
    if path.exists():
        if not path.is_dir():
            raise ExportError(f"CONAN_HOME is not a directory: {path}")
        return
    try:
        path.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        if path.is_dir():
            return
        raise ExportError(f"CONAN_HOME is not a directory: {path}") from exc
    except OSError as exc:
        raise ExportError(f"Failed to create CONAN_HOME {path}: {exc}") from exc


@contextmanager
def conan_home_session(
    loaded: LoadedConfig,
    layout: ExportLayout,
    platform: PlatformAdapter,
    runner: ConanCommandRunner | None = None,
) -> Iterator[ConanHomeSession]:
    home = layout.conan_home
    _ensure_home_root(home)
    log_event("CONAN_HOME", f"Using isolated CONAN_HOME {home}")
    lock = platform.lock_for(home)
    log_event("LOCK", f"Acquiring CONAN_HOME lock for {home}")
    lock.acquire()
    session: ConanHomeSession | None = None
    failure: BaseException | None = None
    cleanup_failure: BaseException | None = None
    release_failure: BaseException | None = None
    try:
        log_event("LOCK", f"Acquired CONAN_HOME lock for {home}")
        session = ConanHomeSession(
            path=home,
            runner=runner or ConanCommandRunner(),
            export_id=layout.export_id,
            lock=lock,
        )
        session.reconcile_stale_hooks()
        session.initialize(loaded.config.conan_home)
        yield session
    except BaseException as exc:
        failure = exc
    if session is not None:
        try:
            session.cleanup()
        except BaseException as exc:
            cleanup_failure = exc
    try:
        log_event("LOCK", f"Releasing CONAN_HOME lock for {home}", track=False)
        lock.release()
    except BaseException as exc:
        release_failure = exc
    if failure is not None:
        if cleanup_failure is not None or release_failure is not None:
            details = [f"CONAN_HOME session failed: {_error_text(failure)}"]
            if cleanup_failure is not None:
                details.append(f"CONAN_HOME cleanup also failed: {_error_text(cleanup_failure)}")
            if release_failure is not None:
                details.append(f"CONAN_HOME lock release also failed: {_error_text(release_failure)}")
            raise ExportError("\n".join(details)) from failure
        raise failure
    if cleanup_failure is not None:
        if release_failure is None and isinstance(cleanup_failure, ExportError):
            raise cleanup_failure
        details = [f"CONAN_HOME cleanup failed: {_error_text(cleanup_failure)}"]
        if release_failure is not None:
            details.append(f"CONAN_HOME lock release also failed: {_error_text(release_failure)}")
        raise ExportError("\n".join(details)) from cleanup_failure
    if release_failure is not None:
        raise ExportError(f"Failed to release CONAN_HOME lock for {home}: {release_failure}") from release_failure
