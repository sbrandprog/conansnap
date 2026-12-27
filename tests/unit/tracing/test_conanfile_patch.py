import json
from pathlib import Path
from typing import Any

import pytest
from conan.internal.util import runners

from conansnap.model.graph import NodeContext
from conansnap.tracing.patches.conanfile import wrap_conanfile_run
from conansnap.tracing.recorder import TraceRecorder
from conansnap.tracing.state import TraceState, clear_tracing, configure_tracing


class Recipe:
    pass


def make_original(return_code: int, fail: bool = False) -> Any:
    def run(
        self: Any,
        command: str,
        stdout: Any = None,
        cwd: str | None = None,
        ignore_errors: bool = False,
        env: Any = None,
        quiet: bool = False,
        shell: bool = True,
        scope: str = "build",
        stderr: Any = None,
    ) -> int:
        result = runners.conan_run(command, cwd=cwd, shell=shell)
        if fail:
            raise RuntimeError("command failed")
        return result

    return run


def configure(tmp_path: Path) -> TraceState:
    state = TraceState(TraceRecorder(tmp_path / "trace.jsonl"))
    state.enter_phase(
        NodeContext("pkg/1.0", "id", "host", None, None, None, None, None),
        "build",
    )
    configure_tracing(state)
    return state


def records(tmp_path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    ]


def test_wrapper_records_actual_return_code_and_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runners, "conan_run", lambda *args, **kwargs: 7)
    monkeypatch.setenv("CONANSNAP_UNIT_VALUE", "captured")
    configure(tmp_path)
    wrapped = wrap_conanfile_run(make_original(7))
    try:
        result = wrapped(Recipe(), "exit 7", ignore_errors=True, env=None)
    finally:
        clear_tracing()

    assert result == 7
    record = records(tmp_path)[0]
    assert record["command"] == "exit 7"
    assert record["return_code"] == 7
    assert record["ignore_errors"] is True
    assert record["environment"]["CONANSNAP_UNIT_VALUE"] == "captured"


def test_wrapper_records_return_code_when_original_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runners, "conan_run", lambda *args, **kwargs: 5)
    configure(tmp_path)
    wrapped = wrap_conanfile_run(make_original(5, fail=True))
    try:
        with pytest.raises(RuntimeError, match="command failed"):
            wrapped(Recipe(), "exit 5", env=None)
    finally:
        clear_tracing()

    assert records(tmp_path)[0]["return_code"] == 5
