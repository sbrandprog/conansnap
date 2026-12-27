import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from conansnap.config.loader import LoadedConfig
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.platforms.base import PlatformAdapter
from conansnap.preflight import validate_preflight


def reset_output(output: Path) -> None:
    try:
        if output.is_symlink() or (output.exists() and not output.is_dir()):
            output.unlink()
        elif output.is_dir():
            shutil.rmtree(output)
        output.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        raise ExportError(f"Failed to reset output directory {output}: {exc}") from exc


@contextmanager
def output_session(
    loaded: LoadedConfig,
    layout: ExportLayout,
    platform: PlatformAdapter,
    user_home: Path | None = None,
) -> Iterator[Path]:
    validate_preflight(loaded, layout, platform, user_home=user_home)
    lock = platform.lock_for(layout.output)
    lock.acquire()
    try:
        validate_preflight(loaded, layout, platform, user_home=user_home)
        reset_output(layout.output)
        yield layout.output
    finally:
        lock.release()
