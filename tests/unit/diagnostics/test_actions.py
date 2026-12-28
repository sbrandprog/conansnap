from pathlib import Path

import pytest

from conansnap.diagnostics.actions import ActionLog, get_action_log, log_event
from conansnap.errors import ExportError


def test_action_log_writes_utf8_flushed_context(tmp_path: Path) -> None:
    path = tmp_path / "actions.log"
    log = ActionLog(path, "export-1", bundle_root=tmp_path)
    try:
        log.event(
            "PHASE",
            "Привет\nвторая строка",
            node="node-1",
            phase="build",
            operation="op-00000001",
        )
        content = path.read_text(encoding="utf-8")
    finally:
        log.close()

    assert "export=export-1" in content
    assert "node=node-1" in content
    assert "phase=build" in content
    assert "operation=op-00000001" in content
    assert "[PHASE]" in content
    assert "Привет\n    вторая строка" in content


def test_action_log_saves_command_outputs_and_bundle_files(tmp_path: Path) -> None:
    log = ActionLog(tmp_path / "actions.log", "export-1", bundle_root=tmp_path)
    try:
        outputs = log.write_command_output("test command", "out\n", "err\n")
        assert outputs is not None
        assert outputs[0].read_text(encoding="utf-8") == "out\n"
        assert outputs[1].read_text(encoding="utf-8") == "err\n"
        assert outputs[0].parent == tmp_path / "commands"
        bundle_file = log.write_bundle_file("verify/run-1.log", "run one\n")
        assert bundle_file is not None
        assert bundle_file.read_text(encoding="utf-8") == "run one\n"
    finally:
        log.close()


def test_action_log_rejects_unsafe_bundle_path(tmp_path: Path) -> None:
    log = ActionLog(tmp_path / "actions.log", "export-1", bundle_root=tmp_path)
    try:
        with pytest.raises(ExportError, match="Unsafe debug bundle path"):
            log.write_bundle_file("../escape", "x")
    finally:
        log.close()


def test_action_log_exception_contains_traceback_and_last_action(tmp_path: Path) -> None:
    log = ActionLog(tmp_path / "actions.log", "export-1", bundle_root=tmp_path)
    try:
        log.event("STAGE", "before failure")
        try:
            raise RuntimeError("boom")
        except RuntimeError as exc:
            log.log_exception(exc)
        content = (tmp_path / "actions.log").read_text(encoding="utf-8")
    finally:
        log.close()

    assert "Last action: STAGE: before failure" in content
    assert "RuntimeError: boom" in content
    assert "Traceback:" in content


def test_null_action_log_creates_nothing(tmp_path: Path) -> None:
    log = ActionLog(None)
    log.event("INFO", "ignored")
    log.log_exception(RuntimeError("ignored"))
    assert log.write_command_output("x", "a", "b") is None
    assert log.write_bundle_file("x.log", "x") is None
    assert not list(tmp_path.iterdir())


def test_append_mode_and_active_context(tmp_path: Path) -> None:
    path = tmp_path / "actions.log"
    first = ActionLog(path, "export-1", bundle_root=tmp_path)
    first.event("FIRST", "one")
    first.close()
    second = ActionLog(path, "export-1", bundle_root=tmp_path, append=True)
    try:
        second.event("SECOND", "two")
    finally:
        second.close()
    content = path.read_text(encoding="utf-8")
    assert "[FIRST] one" in content
    assert "[SECOND] two" in content
    assert get_action_log().enabled is False
    log_event("IGNORED", "no active log")


def test_action_log_write_failures_are_non_fatal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = ActionLog(tmp_path / "actions.log", "export-1", bundle_root=tmp_path)
    try:

        def failing_write(descriptor: int, data: bytes) -> int:
            raise OSError("disk full")

        monkeypatch.setattr("conansnap.diagnostics.actions.os.write", failing_write)
        log.event("STAGE", "event with \udcff surrogate")
        log.log_exception(RuntimeError("failure"))
        assert log.write_command_output("cmd", "out", "err") is None
        assert log.write_bundle_file("verify/run-1.log", "content") is None
    finally:
        log.close()


def test_error_and_untracked_events_do_not_overwrite_last_action(
    tmp_path: Path,
) -> None:
    path = tmp_path / "actions.log"
    log = ActionLog(path, "export-1", bundle_root=tmp_path)
    try:
        log.event("VERIFY", "build failed")
        log.event("LOCK", "releasing lock", track=False)
        log.log_exception(RuntimeError("first"))
        log.log_exception(RuntimeError("second"))
        content = path.read_text(encoding="utf-8")
    finally:
        log.close()

    assert content.count("Last action: VERIFY: build failed") == 2
