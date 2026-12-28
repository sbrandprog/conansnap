import shutil
import subprocess
import time
from pathlib import Path

from conansnap.diagnostics.actions import get_action_log, log_event
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.platforms.base import PlatformAdapter
from conansnap.verify.environment import verification_environment


def _create_verify_root(path: Path) -> None:
    log_event("VERIFY", f"Creating verification root {path}")
    try:
        path.mkdir(exist_ok=False)
    except OSError as exc:
        raise ExportError(f"Failed to create verification root {path}: {exc}") from exc


def _copy_snapshot(snapshot: Path, destination: Path) -> None:
    if not snapshot.is_dir():
        raise ExportError(f"Snapshot to verify is not a directory: {snapshot}")
    log_event("VERIFY", f"Copying snapshot for verification: {snapshot} -> {destination}")
    try:
        shutil.copytree(snapshot, destination)
    except OSError as exc:
        raise ExportError(f"Failed to copy snapshot {snapshot} to {destination}: {exc}") from exc


def _create_empty_conan_home(path: Path) -> None:
    log_event("VERIFY", f"Creating empty verification CONAN_HOME {path}")
    try:
        path.mkdir(exist_ok=False)
    except OSError as exc:
        raise ExportError(f"Failed to create verification CONAN_HOME {path}: {exc}") from exc


def _check_artifacts(snapshot_copy: Path, run_number: int) -> None:
    artifact_root = snapshot_copy / "out" / "artifact"
    log_event(
        "VERIFY",
        f"Checking artifacts for verification build {run_number} in {artifact_root}",
    )
    if artifact_root.is_symlink() or not artifact_root.is_dir():
        log_event(
            "VERIFY",
            f"Verification build {run_number} has no artifact directory {artifact_root}",
        )
        raise ExportError(
            f"Verification build {run_number} did not produce artifact directory {artifact_root}"
        )
    found: list[str] = []
    for entry in artifact_root.iterdir():
        if entry.is_symlink() or not entry.is_file():
            continue
        try:
            size = entry.stat().st_size
        except OSError as exc:
            if found:
                continue
            raise ExportError(
                f"Failed to inspect verification artifact {entry}: {exc}"
            ) from exc
        if size > 0:
            found.append(f"{entry} ({size} bytes)")
    if found:
        log_event(
            "VERIFY",
            f"Verification build {run_number} copied artifacts: "
            + ", ".join(sorted(found)),
        )
        return
    log_event(
        "VERIFY",
        f"Verification build {run_number} produced no non-empty regular artifacts",
    )
    raise ExportError(
        f"Verification build {run_number} produced no non-empty regular artifacts in {artifact_root}"
    )


def _verify_log_content(
    build_script: Path,
    verify_root: Path,
    run_number: int,
    duration: float,
    return_code: int | None,
    stdout: str,
    stderr: str,
    stdout_path: Path | None,
    stderr_path: Path | None,
    error: str | None = None,
) -> str:
    lines = [
        f"Verification build {run_number}",
        f"command: /bin/bash {build_script}",
        f"cwd: {verify_root}",
        f"duration: {duration:.3f}s",
        f"return_code: {return_code if return_code is not None else 'not started'}",
    ]
    if stdout_path is not None:
        lines.append(f"stdout_file: {stdout_path}")
    if stderr_path is not None:
        lines.append(f"stderr_file: {stderr_path}")
    if error is not None:
        lines.append(f"error: {error}")
    lines.extend(["--- stdout ---", stdout.rstrip("\n"), "--- stderr ---", stderr.rstrip("\n")])
    return "\n".join(lines) + "\n"


def _run_build(
    snapshot_copy: Path,
    verify_root: Path,
    environment: dict[str, str],
    run_number: int,
) -> None:
    build_script = snapshot_copy / "build.sh"
    if build_script.is_symlink() or not build_script.is_file():
        raise ExportError(f"Snapshot runner is missing: {build_script}")
    log = get_action_log()
    debug_enabled = log.enabled
    log_event(
        "VERIFY",
        f"Starting verification build {run_number}: "
        f"/bin/bash {build_script} (cwd={verify_root})",
    )
    started = time.perf_counter()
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
        duration = time.perf_counter() - started
        if debug_enabled:
            content = _verify_log_content(
                build_script,
                verify_root,
                run_number,
                duration,
                None,
                "",
                "",
                None,
                None,
                str(exc),
            )
            log.write_bundle_file(f"verify/run-{run_number}.log", content)
        log_event(
            "VERIFY",
            f"Failed to start verification build {run_number}: {exc}",
        )
        raise ExportError(f"Failed to start verification build {run_number}: {exc}") from exc
    duration = time.perf_counter() - started
    output_paths = (
        log.write_command_output(f"verify-run-{run_number}", completed.stdout, completed.stderr)
        if debug_enabled
        else None
    )
    stdout_path = output_paths[0] if output_paths is not None else None
    stderr_path = output_paths[1] if output_paths is not None else None
    if debug_enabled:
        content = _verify_log_content(
            build_script,
            verify_root,
            run_number,
            duration,
            completed.returncode,
            completed.stdout,
            completed.stderr,
            stdout_path,
            stderr_path,
        )
        run_log = log.write_bundle_file(f"verify/run-{run_number}.log", content)
        log_event(
            "VERIFY",
            f"Finished verification build {run_number}: "
            f"code={completed.returncode} duration={duration:.3f}s "
            f"log={run_log} stdout={stdout_path} stderr={stderr_path}",
        )
    else:
        log_event(
            "VERIFY",
            f"Finished verification build {run_number}: "
            f"code={completed.returncode} duration={duration:.3f}s",
        )
    if completed.returncode != 0:
        details = completed.stderr.strip() or completed.stdout.strip()
        message = (
            f"Verification build {run_number} failed with code {completed.returncode}: "
            f"{build_script}"
        )
        if details:
            message = f"{message}\n{details}"
        log_event("VERIFY", message)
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
    debug_enabled = get_action_log().enabled
    log_event(
        "VERIFY",
        f"Preparing verification: snapshot={snapshot} root={verify_root}",
    )
    created = False
    failure: BaseException | None = None
    try:
        _create_verify_root(verify_root)
        created = True
        snapshot_copy = verify_root / "snapshot"
        conan_home = verify_root / "conan-home"
        _copy_snapshot(snapshot, snapshot_copy)
        _create_empty_conan_home(conan_home)
        environment = verification_environment(platform, conan_home)
        log_event(
            "VERIFY",
            f"Verification environment: CONAN_HOME={environment.get('CONAN_HOME')} "
            f"PATH={environment.get('PATH')}",
        )
        for run_number in (1, 2):
            _run_build(snapshot_copy, verify_root, environment, run_number)
    except BaseException as exc:
        failure = exc
        log_event("VERIFY", f"Verification failed: {exc}")

    cleanup_failure: str | None = None
    if created and failure is not None and debug_enabled:
        log_event(
            "VERIFY",
            f"Preserving verification root after failure for diagnostics: {verify_root}",
            track=False,
        )
    elif created:
        log_event(
            "VERIFY",
            f"Cleaning verification root {verify_root}",
            track=False,
        )
        cleanup_failure = _cleanup_verify_root(verify_root)
        if cleanup_failure is not None:
            log_event(
                "VERIFY",
                f"Failed to clean verification root {verify_root}: {cleanup_failure}",
            )
        else:
            log_event(
                "VERIFY",
                f"Removed verification root {verify_root}",
                track=False,
            )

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
