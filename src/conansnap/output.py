import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from conansnap.config.loader import LoadedConfig
from conansnap.diagnostics.actions import log_event
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.platforms.base import PlatformAdapter
from conansnap.preflight import validate_preflight


def reset_output(output: Path) -> None:
    log_event("OUTPUT", f"Resetting output directory {output}")
    try:
        if output.is_symlink() or (output.exists() and not output.is_dir()):
            output.unlink()
        elif output.is_dir():
            shutil.rmtree(output)
        output.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        raise ExportError(f"Failed to reset output directory {output}: {exc}") from exc
    log_event("OUTPUT", f"Output directory prepared: {output}")


@contextmanager
def output_session(
    loaded: LoadedConfig,
    layout: ExportLayout,
    platform: PlatformAdapter,
    user_home: Path | None = None,
) -> Iterator[Path]:
    log_event("PREFLIGHT", f"Validating paths before lock for {layout.output}")
    validate_preflight(loaded, layout, platform, user_home=user_home)
    lock = platform.lock_for(layout.output)
    log_event("LOCK", f"Acquiring output lock for {layout.output}")
    lock.acquire()
    log_event("LOCK", f"Acquired output lock for {layout.output}")
    try:
        validate_preflight(loaded, layout, platform, user_home=user_home)
        log_event("PREFLIGHT", f"Paths validated under output lock for {layout.output}")
        reset_output(layout.output)
        yield layout.output
    finally:
        log_event("LOCK", f"Releasing output lock for {layout.output}", track=False)
        lock.release()
