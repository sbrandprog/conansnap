import shutil
import subprocess
from pathlib import Path

from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.platforms.base import PlatformAdapter
from conansnap.verify.environment import verification_environment


def _create_verify_root(path: Path) -> None:
    try:
        path.mkdir(exist_ok=False)
    except OSError as exc:
        raise ExportError(f"Failed to create verification root {path}: {exc}") from exc


def _copy_snapshot(snapshot: Path, destination: Path) -> None:
    if not snapshot.is_dir():
        raise ExportError(f"Snapshot to verify is not a directory: {snapshot}")
    try:
        shutil.copytree(snapshot, destination)
    except OSError as exc:
        raise ExportError(f"Failed to copy snapshot {snapshot} to {destination}: {exc}") from exc


def _create_empty_conan_home(path: Path) -> None:
    try:
        path.mkdir(exist_ok=False)
    except OSError as exc:
        raise ExportError(f"Failed to create verification CONAN_HOME {path}: {exc}") from exc


def _check_artifacts(snapshot_copy: Path, run_number: int) -> None:
    artifact_root = snapshot_copy / "out" / "artifact"
    if artifact_root.is_symlink() or not artifact_root.is_dir():
        raise ExportError(
            f"Verification build {run_number} did not produce artifact directory {artifact_root}"
        )
    for entry in artifact_root.iterdir():
        if entry.is_symlink() or not entry.is_file():
            continue
        try:
            if entry.stat().st_size > 0:
                return
        except OSError as exc:
            raise ExportError(f"Failed to inspect verification artifact {entry}: {exc}") from exc
    raise ExportError(
        f"Verification build {run_number} produced no non-empty regular artifacts in {artifact_root}"
    )


def _run_build(
    snapshot_copy: Path,
    verify_root: Path,
    environment: dict[str, str],
    run_number: int,
) -> None:
    build_script = snapshot_copy / "build.sh"
    if build_script.is_symlink() or not build_script.is_file():
        raise ExportError(f"Snapshot runner is missing: {build_script}")
    try:
        completed = subprocess.run(
            ["/bin/bash", str(build_script)],
            cwd=verify_root,
            env=environment,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise ExportError(f"Failed to start verification build {run_number}: {exc}") from exc
    if completed.returncode != 0:
        details = completed.stderr.strip() or completed.stdout.strip()
        message = (
            f"Verification build {run_number} failed with code {completed.returncode}: "
            f"{build_script}"
        )
        if details:
            message = f"{message}\n{details}"
        raise ExportError(message)
    _check_artifacts(snapshot_copy, run_number)


def _cleanup_verify_root(path: Path) -> str | None:
    try:
        shutil.rmtree(path)
    except OSError as exc:
        return str(exc)
    return None


def verify_snapshot(layout: ExportLayout, platform: PlatformAdapter, snapshot: Path) -> None:
    verify_root = layout.verify_root
    _create_verify_root(verify_root)

    failure: Exception | None = None
    try:
        snapshot_copy = verify_root / "snapshot"
        conan_home = verify_root / "conan-home"
        _copy_snapshot(snapshot, snapshot_copy)
        _create_empty_conan_home(conan_home)
        environment = verification_environment(platform, conan_home)
        for run_number in (1, 2):
            _run_build(snapshot_copy, verify_root, environment, run_number)
    except Exception as exc:
        failure = exc

    cleanup_failure = _cleanup_verify_root(verify_root)

    if failure is not None and cleanup_failure is not None:
        raise ExportError(
            f"Snapshot verification failed: {failure}\n"
            f"Cleanup of verification root {verify_root} also failed: {cleanup_failure}"
        ) from failure
    if failure is not None:
        if isinstance(failure, ExportError):
            raise failure
        raise ExportError(f"Snapshot verification failed: {failure}") from failure
    if cleanup_failure is not None:
        raise ExportError(
            f"Failed to clean verification root {verify_root}: {cleanup_failure}"
        )
