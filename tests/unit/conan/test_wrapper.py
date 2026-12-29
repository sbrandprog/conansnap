from pathlib import Path
from types import SimpleNamespace

import pytest

from conansnap.conan import wrapper
from conansnap.errors import ExportError


@pytest.mark.parametrize("major, minor", [(3, 11), (3, 13), (4, 12)])
def test_validate_runtime_rejects_unsupported_python(
    monkeypatch: pytest.MonkeyPatch, major: int, minor: int
) -> None:
    monkeypatch.setattr(
        wrapper.sys,
        "version_info",
        SimpleNamespace(major=major, minor=minor),
    )

    with pytest.raises(ExportError, match="Python 3.12"):
        wrapper.validate_runtime()


@pytest.mark.parametrize("version", ["2.32.9", "3.0.0", "not-a-version"])
def test_validate_runtime_rejects_unsupported_conan(
    monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    monkeypatch.setattr("conan.__version__", version)

    with pytest.raises(ExportError, match="Unsupported Conan version"):
        wrapper.validate_runtime()


def test_plain_wrapper_uses_python_conan(capsys: pytest.CaptureFixture[str]) -> None:
    assert wrapper.run_conan(["--version"]) == 0
    assert "Conan version" in capsys.readouterr().out


def test_preload_failure_has_no_hook_only_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    called = False

    def fail_preload() -> None:
        raise RuntimeError("preload failed")

    def conan_main(arguments: list[str]) -> None:
        nonlocal called
        called = True

    monkeypatch.setattr(wrapper, "install_preload", fail_preload)
    monkeypatch.setattr("conan.cli.cli.main", conan_main)

    with pytest.raises(ExportError, match="fallback to hook-only"):
        wrapper.run_conan(["build"], trace_path=tmp_path / "trace.jsonl")

    assert not called
