import fcntl
import os
import tempfile
from pathlib import Path

from conansnap.errors import ExportError
from conansnap.platforms.base import PlatformAdapter, PlatformLock


class UnixPathLock(PlatformLock):
    def __init__(self, protected_path: Path) -> None:
        self.protected_path = protected_path
        self.lock_path = protected_path.with_name(f"{protected_path.name}.conansnap.lock")
        self._file_descriptor: int | None = None

    def acquire(self) -> None:
        if self._file_descriptor is not None:
            raise ExportError(f"Lock is already acquired: {self.lock_path}")
        try:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        except OSError as exc:
            raise ExportError(f"Failed to open lock file {self.lock_path}: {exc}") from exc
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException as exc:
            try:
                os.close(descriptor)
            except OSError:
                pass
            if isinstance(exc, OSError):
                raise ExportError(f"Failed to acquire lock for {self.protected_path}: {exc}") from exc
            raise
        self._file_descriptor = descriptor

    def release(self) -> None:
        descriptor = self._file_descriptor
        self._file_descriptor = None
        if descriptor is None:
            return
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)
        except OSError as exc:
            raise ExportError(f"Failed to release lock for {self.protected_path}: {exc}") from exc


class UnixPlatform(PlatformAdapter):
    def canonical_path(self, path: Path) -> Path:
        absolute = Path(os.path.abspath(path))
        return absolute.resolve(strict=False)

    def temporary_root(self) -> Path:
        return Path(tempfile.gettempdir()).absolute()

    def lock_for(self, path: Path) -> UnixPathLock:
        return UnixPathLock(self.canonical_path(path))

    def baseline_environment(self) -> dict[str, str]:
        allowed = {"HOME", "SHELL", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "TZ"}
        return {name: value for name, value in os.environ.items() if name in allowed}

    def system_path(self) -> tuple[Path, ...]:
        return (Path("/usr/local/bin"), Path("/usr/bin"), Path("/bin"))
