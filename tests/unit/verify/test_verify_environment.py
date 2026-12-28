from pathlib import Path

import pytest

from conansnap.platforms.unix import UnixPlatform
from conansnap.verify.environment import verification_environment


def test_verification_environment_uses_system_baseline_and_empty_conan_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", "/test/home")
    monkeypatch.setenv("LANG", "C.UTF-8")
    monkeypatch.setenv("SECRET_VALUE", "secret")
    monkeypatch.setenv("PATH", "/custom/bin:/other/bin")
    monkeypatch.setenv("CONAN_HOME", "/original/conan-home")
    conan_home = tmp_path / "verify conan home"

    environment = verification_environment(UnixPlatform(), conan_home)

    assert environment["HOME"] == "/test/home"
    assert environment["LANG"] == "C.UTF-8"
    assert environment["PATH"] == "/usr/local/bin:/usr/bin:/bin"
    assert environment["CONAN_HOME"] == str(conan_home)
    assert "SECRET_VALUE" not in environment
    assert "/custom/bin" not in environment["PATH"]
    assert "/original/conan-home" not in environment.values()
