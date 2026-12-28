import os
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
from conansnap.platforms.base import PlatformAdapter, PlatformLock

HOME_MARKER = "__conansnap_home__"


@dataclass
class ConanHomeSession:
    path: Path
    runner: ConanCommandRunner
    export_id: str = "session"
    lock: PlatformLock | None = None
    initialized_now: bool = False
    temporary_paths: list[Path] = field(default_factory=list)

    @property
    def marker(self) -> Path:
        return self.path / HOME_MARKER

    def initialize(self, config: ConanHomeConfig) -> None:
        if self.marker.exists():
            if not self.marker.is_file():
                raise ExportError(f"CONAN_HOME marker is not a file: {self.marker}")
            log_event("CONAN_HOME", f"Reusing initialized CONAN_HOME {self.path}")
            self.initialized_now = False
            return
        log_event("CONAN_HOME", f"Initializing CONAN_HOME {self.path}")
        for source in config.config_install:
            arguments = ["config", "install", source.source, "--type", source.type]
            if source.args is not None:
                arguments.extend(["--args", source.args])
            self.runner.run(arguments, self.path)
        try:
            self.marker.write_text("", encoding="utf-8")
        except OSError as exc:
            raise ExportError(f"Failed to create CONAN_HOME marker {self.marker}: {exc}") from exc
        self.initialized_now = True
        log_event("CONAN_HOME", f"CONAN_HOME initialized at {self.path}")

    def install_tracing_hook(self) -> Path:
        hook_path = self.path / "extensions" / "hooks" / f"hook_conansnap_{self.export_id}.py"
        log_event("CONAN_HOME", f"Installing tracing hook {hook_path}")
        self.register_temporary_path(hook_path)
        hook_path.parent.mkdir(parents=True, exist_ok=True)
        hook_source = resources.files("conansnap.resources").joinpath("hooks/hook_conansnap.py")
        hook_path.write_text(hook_source.read_text(encoding="utf-8"), encoding="utf-8")
        return hook_path

    def register_temporary_path(self, path: Path) -> None:
        temporary_path = path if path.is_absolute() else self.path / path
        temporary_path = Path(os.path.abspath(temporary_path))
        try:
            temporary_path.relative_to(self.path)
        except ValueError as exc:
            raise ExportError(f"Temporary CONAN_HOME path is outside home: {path}") from exc
        if temporary_path == self.path or temporary_path == self.marker:
            raise ExportError(f"Refusing to register protected CONAN_HOME path: {path}")
        self.temporary_paths.append(temporary_path)

    def cleanup(self) -> None:
        log_event(
            "CONAN_HOME",
            f"Cleaning temporary files in CONAN_HOME {self.path}",
            track=False,
        )
        try:
            for path in reversed(self.temporary_paths):
                if path.is_symlink() or (path.exists() and not path.is_dir()):
                    path.unlink(missing_ok=True)
                elif path.is_dir():
                    if any(path.iterdir()):
                        raise ExportError(f"Temporary CONAN_HOME directory is not empty: {path}")
                    path.rmdir()
        except OSError as exc:
            log_event(
                "CONAN_HOME",
                f"Failed to clean CONAN_HOME {self.path}: {exc}",
            )
            raise ExportError(f"Failed to clean CONAN_HOME {self.path}: {exc}") from exc
        self.temporary_paths.clear()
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
    log_event("LOCK", f"Acquired CONAN_HOME lock for {home}")
    session = ConanHomeSession(
        path=home,
        runner=runner or ConanCommandRunner(),
        export_id=layout.export_id,
        lock=lock,
    )
    try:
        session.initialize(loaded.config.conan_home)
        yield session
    finally:
        try:
            session.cleanup()
        finally:
            log_event("LOCK", f"Releasing CONAN_HOME lock for {home}", track=False)
            lock.release()
