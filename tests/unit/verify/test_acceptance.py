import hashlib
import shlex
import shutil
from pathlib import Path
from typing import Any

import pytest

from conansnap.config.loader import load_config
from conansnap.diagnostics.debug import open_debug_session
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform
from conansnap.verify import acceptance
from conansnap.verify.acceptance import verify_snapshot


def make_layout(
    tmp_path: Path,
    config_data: dict[str, Any],
    make_config_file: Any,
) -> ExportLayout:
    temp_root = tmp_path / "temporary"
    temp_root.mkdir()
    loaded = load_config(make_config_file(config_data))
    return ExportLayout.create(loaded, temp_root=temp_root, platform=UnixPlatform())


def make_debug_layout(
    tmp_path: Path,
    config_data: dict[str, Any],
    make_config_file: Any,
) -> tuple[Any, ExportLayout]:
    config_data["debug"] = {"enabled": True}
    temp_root = tmp_path / "temporary"
    temp_root.mkdir()
    loaded = load_config(make_config_file(config_data))
    layout = ExportLayout.create(
        loaded, temp_root=temp_root, platform=UnixPlatform()
    )
    return loaded, layout


def write_snapshot(path: Path, script: str) -> Path:
    path.mkdir()
    build_script = path / "build.sh"
    build_script.write_text(f"#!/usr/bin/env bash\n{script}\n", encoding="utf-8")
    build_script.chmod(0o755)
    return path


def tree_hashes(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            result[path.relative_to(root).as_posix()] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return result


def artifact_script(log: Path, *, second_artifact: bool = True) -> str:
    quoted_log = shlex.quote(str(log))
    second_run = "yes" if second_artifact else "no"
    return f"""
root=${{BASH_SOURCE[0]%/*}}
printf '%s\\n' "$root" >> {quoted_log}
printf '%s\\n' "$CONAN_HOME" >> {quoted_log}
printf '%s\\n' "$PATH" >> {quoted_log}
printf '%s\\n' "${{VERIFY_SECRET-unset}}" >> {quoted_log}
printf '%s\\n' "${{HOME-unset}}" >> {quoted_log}
if [[ -n $(compgen -G "$CONAN_HOME/*" || true) ]]; then
    exit 9
fi
rm -rf -- "$root/out"
mkdir -p -- "$root/out/artifact"
runs=$(( $(wc -l < {quoted_log}) / 5 ))
if [[ $runs -eq 2 && {shlex.quote(second_run)} == no ]]; then
    : > "$root/out/artifact/demo.tar.gz"
else
    printf package > "$root/out/artifact/demo.tar.gz"
fi
"""


def test_verify_runs_two_builds_at_relocated_path_checks_artifacts_and_cleans_up(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    layout = make_layout(tmp_path, config_data, make_config_file)
    log = tmp_path / "verification.log"
    snapshot = write_snapshot(tmp_path / "original snapshot", artifact_script(log))
    original_hashes = tree_hashes(snapshot)

    verify_snapshot(layout, UnixPlatform(), snapshot)

    records = log.read_text(encoding="utf-8").splitlines()
    assert len(records) == 10
    copied_roots = {records[0], records[5]}
    expected_copy = layout.verify_root / "snapshot"
    assert copied_roots == {str(expected_copy)}
    assert " " in str(expected_copy)
    assert str(snapshot) not in copied_roots
    assert records[1] == records[6] == str(layout.verify_root / "conan-home")
    assert records[2] == records[7] == "/usr/local/bin:/usr/bin:/bin"
    assert records[3] == records[8] == "unset"
    assert not layout.verify_root.exists()
    assert tree_hashes(snapshot) == original_hashes
    assert not (snapshot / "out").exists()
    assert not (snapshot / "work").exists()


def test_verify_rejects_missing_nonempty_artifacts_after_second_build(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    layout = make_layout(tmp_path, config_data, make_config_file)
    log = tmp_path / "verification.log"
    snapshot = write_snapshot(
        tmp_path / "snapshot",
        artifact_script(log, second_artifact=False),
    )

    with pytest.raises(ExportError, match="Verification build 2 produced no non-empty"):
        verify_snapshot(layout, UnixPlatform(), snapshot)

    assert len(log.read_text(encoding="utf-8").splitlines()) == 10
    assert not layout.verify_root.exists()


def test_verify_preserves_unrelated_host_environment(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    layout = make_layout(tmp_path, config_data, make_config_file)
    log = tmp_path / "verification.log"
    snapshot = write_snapshot(tmp_path / "snapshot", artifact_script(log))
    monkeypatch.setenv("VERIFY_SECRET", "must-not-leak")
    monkeypatch.setenv("PATH", "/custom/bin:/usr/bin:/bin")
    monkeypatch.setenv("CONAN_HOME", "/original-conan-home")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("LANG", "C.UTF-8")

    verify_snapshot(layout, UnixPlatform(), snapshot)

    records = log.read_text(encoding="utf-8").splitlines()
    assert records[3] == "unset"
    assert records[4] == str(tmp_path / "home")
    assert records[2] == "/usr/local/bin:/usr/bin:/bin"
    assert records[1] == str(layout.verify_root / "conan-home")
    assert "/original-conan-home" not in records


def test_verify_does_not_reuse_existing_verification_root(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    layout = make_layout(tmp_path, config_data, make_config_file)
    layout.verify_root.mkdir()
    sentinel = layout.verify_root / "sentinel"
    sentinel.write_text("keep", encoding="utf-8")
    snapshot = write_snapshot(tmp_path / "snapshot", "exit 0")

    with pytest.raises(ExportError, match="Failed to create verification root"):
        verify_snapshot(layout, UnixPlatform(), snapshot)

    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_verify_reports_build_and_cleanup_errors_once(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    layout = make_layout(tmp_path, config_data, make_config_file)
    snapshot = write_snapshot(tmp_path / "snapshot", "exit 7")
    calls: list[Path] = []
    original_rmtree = shutil.rmtree

    def failing_rmtree(path: Path) -> None:
        calls.append(path)
        raise OSError("denied")

    monkeypatch.setattr(acceptance.shutil, "rmtree", failing_rmtree)

    with pytest.raises(ExportError) as error:
        verify_snapshot(layout, UnixPlatform(), snapshot)

    message = str(error.value)
    assert "Verification build 1 failed with code 7" in message
    assert "denied" in message
    assert str(layout.verify_root) in message
    assert calls == [layout.verify_root]
    original_rmtree(layout.verify_root)


def test_verify_reports_cleanup_error_after_successful_builds(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    layout = make_layout(tmp_path, config_data, make_config_file)
    snapshot = write_snapshot(tmp_path / "snapshot", artifact_script(tmp_path / "log"))
    calls: list[Path] = []
    original_rmtree = shutil.rmtree

    def failing_rmtree(path: Path) -> None:
        calls.append(path)
        raise OSError("denied")

    monkeypatch.setattr(acceptance.shutil, "rmtree", failing_rmtree)

    with pytest.raises(ExportError) as error:
        verify_snapshot(layout, UnixPlatform(), snapshot)

    message = str(error.value)
    assert "Failed to clean verification root" in message
    assert str(layout.verify_root) in message
    assert "denied" in message
    assert calls == [layout.verify_root]
    original_rmtree(layout.verify_root)


def test_verify_cleans_after_base_exception(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    layout = make_layout(tmp_path, config_data, make_config_file)
    snapshot = write_snapshot(tmp_path / "snapshot", "exit 0")

    def interrupt(*args: Any, **kwargs: Any) -> None:
        raise KeyboardInterrupt("interrupted")

    monkeypatch.setattr(acceptance, "_run_build", interrupt)

    with pytest.raises(ExportError, match="Snapshot verification failed: interrupted"):
        verify_snapshot(layout, UnixPlatform(), snapshot)

    assert not layout.verify_root.exists()


def test_verify_debug_keeps_logs_and_removes_work_after_success(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    loaded, layout = make_debug_layout(tmp_path, config_data, make_config_file)
    log = tmp_path / "verification.log"
    snapshot = write_snapshot(tmp_path / "snapshot", artifact_script(log))

    with open_debug_session(loaded, layout, UnixPlatform()) as debug:
        verify_snapshot(layout, UnixPlatform(), snapshot)
        debug_root = debug.root

    assert debug_root is not None
    assert not layout.verify_root.exists()
    actions = (debug_root / "actions.log").read_text(encoding="utf-8")
    assert "Verification environment" in actions
    assert "Finished verification build 1" in actions
    assert "Finished verification build 2" in actions
    run1 = (debug_root / "verify/run-1.log").read_text(encoding="utf-8")
    run2 = (debug_root / "verify/run-2.log").read_text(encoding="utf-8")
    assert "Verification build 1" in run1
    assert "Verification build 2" in run2
    assert list((debug_root / "commands").glob("*verify-run-1.stdout.txt"))
    assert list((debug_root / "commands").glob("*verify-run-2.stderr.txt"))
    assert (debug_root / "verify work").exists() is False


def test_verify_debug_preserves_failed_verification_copy_and_logs(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loaded, layout = make_debug_layout(tmp_path, config_data, make_config_file)
    snapshot = write_snapshot(tmp_path / "snapshot", "exit 7\n")
    calls: list[Path] = []
    original_rmtree = shutil.rmtree

    def track_rmtree(path: Path) -> None:
        calls.append(path)
        original_rmtree(path)

    monkeypatch.setattr(acceptance.shutil, "rmtree", track_rmtree)

    with open_debug_session(loaded, layout, UnixPlatform()):
        with pytest.raises(ExportError, match="Verification build 1 failed with code 7"):
            verify_snapshot(layout, UnixPlatform(), snapshot)
        debug_root = layout.debug_root

    assert calls == []
    assert layout.verify_root.is_dir()
    assert (layout.verify_root / "snapshot").is_dir()
    assert debug_root is not None
    actions = (debug_root / "actions.log").read_text(encoding="utf-8")
    assert "Preserving verification root after failure" in actions
    assert (debug_root / "verify/run-1.log").is_file()
    assert "return_code: 7" in (debug_root / "verify/run-1.log").read_text(
        encoding="utf-8"
    )


def test_verify_debug_cleanup_failure_reports_and_preserves_path(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loaded, layout = make_debug_layout(tmp_path, config_data, make_config_file)
    snapshot = write_snapshot(tmp_path / "snapshot", artifact_script(tmp_path / "log"))
    original_rmtree = shutil.rmtree

    def failing_rmtree(path: Path) -> None:
        raise OSError("denied")

    monkeypatch.setattr(acceptance.shutil, "rmtree", failing_rmtree)

    with open_debug_session(loaded, layout, UnixPlatform()):
        with pytest.raises(ExportError) as error:
            verify_snapshot(layout, UnixPlatform(), snapshot)
        debug_root = layout.debug_root

    message = str(error.value)
    assert "Failed to clean verification root" in message
    assert str(layout.verify_root) in message
    assert layout.verify_root.is_dir()
    assert debug_root is not None
    assert (debug_root / "verify/run-2.log").is_file()
    original_rmtree(layout.verify_root)
