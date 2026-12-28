import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from conansnap.config.loader import LoadedConfig
from conansnap.diagnostics.actions import log_event
from conansnap.errors import ExportError, PreflightError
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
    initial = validate_preflight(loaded, layout, platform, user_home=user_home)
    lock = platform.lock_for(initial.output)
    log_event("LOCK", f"Acquiring output lock for {initial.output}")
    lock.acquire()
    failure: BaseException | None = None
    try:
        log_event("LOCK", f"Acquired output lock for {initial.output}")
        repeated = validate_preflight(loaded, layout, platform, user_home=user_home)
        if repeated.output != initial.output:
            raise PreflightError(
                f"Canonical output path changed while acquiring the output lock: "
                f"{initial.output} -> {repeated.output}"
            )
        log_event("PREFLIGHT", f"Paths validated under output lock for {initial.output}")
        reset_output(initial.output)
        yield initial.output
    except BaseException as exc:
        failure = exc
        raise
    finally:
        try:
            log_event("LOCK", f"Releasing output lock for {initial.output}", track=False)
            lock.release()
        except BaseException as cleanup:
            if failure is not None:
                raise ExportError(
                    f"Export failed: {failure}\n"
                    f"Releasing output lock for {initial.output} also failed: {cleanup}"
                ) from failure
            raise ExportError(
                f"Failed to release output lock for {initial.output}: {cleanup}"
            ) from cleanup
