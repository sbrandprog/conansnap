import os
from pathlib import Path

import pytest

from conansnap.errors import ExportError
from conansnap.platforms.unix import UnixPlatform


def test_canonical_path_resolves_existing_symlink_parent(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)

    canonical = UnixPlatform().canonical_path(link / "missing" / "child")

    assert canonical == real / "missing" / "child"


def test_lock_is_exclusive_and_reusable(tmp_path: Path) -> None:
    platform = UnixPlatform()
    protected = tmp_path / "output"
    first = platform.lock_for(protected)
    second = platform.lock_for(protected)

    first.acquire()
    try:
        with pytest.raises(ExportError, match="Failed to acquire lock"):
            second.acquire()
        assert first.lock_path == tmp_path / "output.conansnap.lock"
        assert first.lock_path.parent == protected.parent
        assert first.lock_path.exists()
    finally:
        first.release()

    second.acquire()
    second.release()


def test_baseline_environment_filters_host_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HOME", "/test/home")
    monkeypatch.setenv("LANG", "C.UTF-8")
    monkeypatch.setenv("SECRET_VALUE", "secret")
    monkeypatch.setenv("PATH", "/custom/path")

    baseline = UnixPlatform().baseline_environment()

    assert baseline["HOME"] == "/test/home"
    assert baseline["LANG"] == "C.UTF-8"
    assert "SECRET_VALUE" not in baseline
    assert "PATH" not in baseline


def test_system_path_is_predefined(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", os.pathsep.join(["/custom/bin", "/other/bin"]))

    assert UnixPlatform().system_path() == (
        Path("/usr/local/bin"),
        Path("/usr/bin"),
        Path("/bin"),
    )
